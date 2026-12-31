"""GEN-CORRECT: the in-process submission path of the correction dispatcher.

The runtime is a labelled stub (it records what it receives); no store, model or network.
Pre-mortem rows: ATK-COR-BIND-01/03 (the prior material reaches the gate unchanged),
ATK-COR-SPY-02 (no planning factory call is needed for the prior), and the restart rule
(a reserved job without its in-memory prior fails closed instead of planning again).
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.correction_gate import CorrectionGateInvocation, PriorGenerationMaterial
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_jobs_api import (
    IN_PROCESS_JOB_ID,
    CorrectionJobSubmissionEnvelope,
    DurableCorrectionDispatcher,
)
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN_SHA256, EditReferencePlan
from image_correction.user_supplied_references import (
    USER_REFERENCE_DIGESTS_KEY,
    UserSuppliedReference,
    declare_user_references,
)
from tests.config_factories import EmptyQueue, queue_settings
from tests.unit.test_correction_gate import _gate_invocation, _request
from tests.unit.test_correction_gate_prior import NO_BUNDLE, generation_ledger

JOB_ID = "gen-0123456789abcdef01234567-correction"


class StubRuntime:
    """Records submissions, planning invocations and background failures."""

    def __init__(self) -> None:
        self.store = SimpleNamespace(
            get_job=lambda _job_id: None, waiting_queue=lambda _settings: EmptyQueue()
        )
        self.submitted: list[str] = []
        self.planned: list[CorrectionGateInvocation] = []
        self.failures: list[str] = []
        self.stored_references: list[tuple[str, tuple[Any, ...]]] = []

    def store_user_references(self, job_id: str, references: tuple[Any, ...]) -> None:
        self.stored_references.append((job_id, references))

    def submit(self, request: Any, **_kwargs: Any) -> Any:
        self.submitted.append(request.request_id)
        job = SimpleNamespace(job_id=request.request_id, state=CorrectionJobState.QUEUED)
        return SimpleNamespace(job=job, created=True)

    async def execute_planning(
        self, _submission: Any, invocation: CorrectionGateInvocation
    ) -> tuple[Any, None]:
        self.planned.append(invocation)
        return SimpleNamespace(job_id=JOB_ID, state=CorrectionJobState.NEEDS_REVIEW), None

    def record_background_failure(self, job_id: str) -> None:
        self.failures.append(job_id)


def make(tmp_path: Path) -> tuple[DurableCorrectionDispatcher, StubRuntime, list[int]]:
    runtime = StubRuntime()
    factory_calls: list[int] = []

    def factory(
        _submission: Any, _source: bytes, *, prior: PriorGenerationMaterial | None = None
    ) -> CorrectionGateInvocation:
        factory_calls.append(1)
        return replace(_gate_invocation(tmp_path), prior=prior)

    dispatcher = DurableCorrectionDispatcher(
        runtime=runtime,  # type: ignore[arg-type]
        planning_factory=factory,
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    return dispatcher, runtime, factory_calls


def envelope(request_id: str = JOB_ID, **updates: Any) -> CorrectionJobSubmissionEnvelope:
    request = _request().model_copy(update={"request_id": request_id})
    values: dict[str, Any] = {
        "idempotency_key": "key-1",
        "request": request,
        "source_media_type": "image/png",
        "source_byte_count": 8,
    }
    values.update(updates)
    return CorrectionJobSubmissionEnvelope(**values)


def prior() -> PriorGenerationMaterial:
    ledger = generation_ledger()
    return PriorGenerationMaterial(
        ledger=ledger, ledger_sha256=ledger.sha256, frozen_bundle=NO_BUNDLE
    )


async def settle(dispatcher: DurableCorrectionDispatcher) -> None:
    tasks = list(dispatcher._tasks.values())
    if tasks:
        await asyncio.wait_for(asyncio.wait(tasks), timeout=5)


def test_the_reserved_namespace_matches_only_generation_correction_ids() -> None:
    assert IN_PROCESS_JOB_ID.fullmatch(JOB_ID)
    for other in (
        "gen-0123456789abcdef01234567",
        "gen-0123456789ABCDEF01234567-correction",
        "gen-0123456789abcdef0123456-correction",
        "gen-0123456789abcdef01234567-correction\n",
        "xgen-0123456789abcdef01234567-correction",
        "job-1",
    ):
        assert IN_PROCESS_JOB_ID.fullmatch(other) is None


@pytest.mark.asyncio
async def test_the_prior_material_reaches_the_gate_invocation_unchanged(tmp_path: Path) -> None:
    dispatcher, runtime, factory_calls = make(tmp_path)
    material = prior()
    submission = await dispatcher.submit_in_process(
        envelope(), b"12345678", "actor-1", prior=material
    )
    await settle(dispatcher)
    assert submission.job.job_id == JOB_ID and runtime.submitted == [JOB_ID]
    assert factory_calls == [1] and len(runtime.planned) == 1
    assert runtime.planned[0].prior is material
    # The prior is kept only while planning needs it.
    assert dispatcher._priors == {}


@pytest.mark.asyncio
async def test_the_http_submit_refuses_the_reserved_namespace(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    with pytest.raises(ValueError, match="reserved"):
        await dispatcher.submit(envelope(), b"12345678", "actor-1")
    assert runtime.submitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("request_edit", "ledger_edit"), [(True, False), (False, True)])
async def test_in_process_edit_marker_mismatch_refuses_before_storage(
    tmp_path: Path, request_edit: bool, ledger_edit: bool
) -> None:
    dispatcher, runtime, factory_calls = make(tmp_path)
    material = prior()
    ledger = material.ledger.model_copy(update={"edit_job": "edit-v1" if ledger_edit else None})
    material = replace(material, ledger=ledger, ledger_sha256=ledger.sha256)
    base = envelope()
    request = base.request.model_copy(
        update={
            "edit_job": "edit-v1" if request_edit else None,
            # A metadata claim cannot overwrite the typed prior or request marker.
            "upstream_metadata": {**base.request.upstream_metadata, "edit_job": "edit-v1"},
        }
    )
    with pytest.raises(ValueError, match="in-process correction submission is not admissible"):
        await dispatcher.submit_in_process(
            envelope(request=request), b"12345678", "actor-1", prior=material
        )
    assert runtime.submitted == [] and runtime.stored_references == []
    assert runtime.planned == [] and factory_calls == []


@pytest.mark.asyncio
async def test_a_standalone_job_plans_without_a_prior(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    dispatcher._planning_factory = lambda _submission, _source: _gate_invocation(tmp_path)
    # The direct path; test_queue_services covers a standalone job that comes through the queue.
    await dispatcher._submit(envelope("plain-job"), b"12345678", "actor-1", None)
    await settle(dispatcher)
    assert runtime.planned and runtime.planned[0].prior is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing_prior_plan", "wrong_digest", "wrong_source", "stripped"])
async def test_edit_plan_binding_mismatch_is_refused_before_storage(
    tmp_path: Path, case: str
) -> None:
    dispatcher, runtime, factory_calls = make(tmp_path)
    material = prior()
    base = envelope()
    plan = EditReferencePlan(
        source_sha256=base.request.source_sha256,
        ledger_sha256=material.ledger_sha256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id=base.request.provider_profile_id,
        references=(),
    )
    metadata = {**base.request.upstream_metadata, EDIT_REFERENCE_PLAN_SHA256: plan.sha256}
    if case == "wrong_digest":
        metadata[EDIT_REFERENCE_PLAN_SHA256] = "0" * 64
    if case == "wrong_source":
        plan = plan.model_copy(update={"source_sha256": "0" * 64})
        metadata[EDIT_REFERENCE_PLAN_SHA256] = plan.sha256
    if case == "stripped":
        del metadata[EDIT_REFERENCE_PLAN_SHA256]
    if case != "missing_prior_plan":
        material = replace(material, edit_reference_plan=plan)
    item = envelope(request=base.request.model_copy(update={"upstream_metadata": metadata}))
    with pytest.raises(ValueError, match="edit reference plan does not match"):
        await dispatcher.submit_in_process(item, b"12345678", "actor-1", prior=material)
    assert runtime.submitted == [] and runtime.stored_references == []
    assert factory_calls == [] and runtime.planned == []


@pytest.mark.asyncio
async def test_the_http_submit_refuses_an_edit_reference_plan(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    request = envelope("plain-job").request.model_copy(
        update={"upstream_metadata": {EDIT_REFERENCE_PLAN_SHA256: "0" * 64}}
    )
    with pytest.raises(ValueError, match="in-process submissions"):
        await dispatcher.submit(envelope(request=request), b"12345678", "actor-1")
    assert runtime.submitted == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["plain_id", "curator_bundle", "explicit_references", "bad_prior"])
async def test_an_inadmissible_in_process_submission_is_refused(tmp_path: Path, case: str) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    material: Any = prior()
    if case == "plain_id":
        item = envelope("plain-job")
    elif case == "curator_bundle":
        # Built unvalidated: only the dispatcher's own admission rule is under test.
        item = CorrectionJobSubmissionEnvelope.model_construct(
            **{**envelope().__dict__, "reference_bundle": SimpleNamespace()}
        )
    elif case == "explicit_references":
        request = _request().model_copy(
            update={"request_id": JOB_ID, "explicit_reference_ids": ("ref-1",)}
        )
        item = envelope(request=request)
    else:
        item = envelope()
        material = object()
    expected = TypeError if case == "bad_prior" else (ValueError, Exception)
    with pytest.raises(expected):
        await dispatcher.submit_in_process(item, b"12345678", "actor-1", prior=material)
    assert runtime.submitted == [] and runtime.planned == []


def user_reference(data: bytes = b"ref-bytes", subject: str = "red coat") -> UserSuppliedReference:
    return UserSuppliedReference(
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        subject=subject,
        data=data,
    )


def with_declaration(*references: UserSuppliedReference) -> CorrectionJobSubmissionEnvelope:
    base = envelope()
    request = base.request.model_copy(
        update={
            "upstream_metadata": {
                **base.request.upstream_metadata,
                **declare_user_references(references),
            }
        }
    )
    return envelope(request=request)


@pytest.mark.asyncio
async def test_declared_user_references_are_stored_before_planning_starts(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    items = (user_reference(b"one"), user_reference(b"two", "blue hat"))
    await dispatcher.submit_in_process(
        with_declaration(*items), b"12345678", "actor-1", prior=prior(), user_references=items
    )
    await settle(dispatcher)
    assert runtime.stored_references == [(JOB_ID, items)]
    assert len(runtime.planned) == 1


@pytest.mark.asyncio
async def test_a_job_without_user_references_stores_none(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    await dispatcher.submit_in_process(envelope(), b"12345678", "actor-1", prior=prior())
    await settle(dispatcher)
    assert runtime.stored_references == [] and len(runtime.planned) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["bytes_without_declaration", "declaration_without_bytes", "order", "subject"]
)
async def test_references_that_differ_from_the_digest_bound_declaration_are_refused(
    tmp_path: Path, case: str
) -> None:
    # Example C11: the dispatcher never stores bytes the request digest does not name.
    dispatcher, runtime, _ = make(tmp_path)
    one, two = user_reference(b"one"), user_reference(b"two", "blue hat")
    item, given = {
        "bytes_without_declaration": (envelope(), (one,)),
        "declaration_without_bytes": (with_declaration(one), ()),
        "order": (with_declaration(one, two), (two, one)),
        "subject": (with_declaration(one), (user_reference(b"one", "green hat"),)),
    }[case]
    with pytest.raises(ValueError, match="not admissible"):
        await dispatcher.submit_in_process(
            item, b"12345678", "actor-1", prior=prior(), user_references=given
        )
    assert runtime.submitted == [] and runtime.stored_references == []


@pytest.mark.asyncio
async def test_a_malformed_declaration_is_refused_before_any_write(tmp_path: Path) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    base = envelope()
    broken = envelope(
        request=base.request.model_copy(
            update={"upstream_metadata": {USER_REFERENCE_DIGESTS_KEY: "a" * 64}}
        )
    )
    with pytest.raises(ValueError, match="not admissible"):
        await dispatcher.submit_in_process(broken, b"12345678", "actor-1", prior=prior())
    assert runtime.submitted == []


@pytest.mark.asyncio
async def test_a_failed_reference_store_ends_the_job_and_never_plans(tmp_path: Path) -> None:
    dispatcher, runtime, factory_calls = make(tmp_path)

    def failing(_job_id: str, _references: tuple[Any, ...]) -> None:
        raise ValueError("test-owned store failure")

    runtime.store_user_references = failing  # type: ignore[method-assign]
    item = user_reference()
    with pytest.raises(ValueError, match="store failure"):
        await dispatcher.submit_in_process(
            with_declaration(item), b"12345678", "actor-1", prior=prior(), user_references=(item,)
        )
    assert runtime.failures == [JOB_ID] and runtime.planned == [] and factory_calls == []
    assert dispatcher._priors == {}


@pytest.mark.asyncio
async def test_a_reserved_job_without_its_prior_fails_closed_after_a_restart(
    tmp_path: Path,
) -> None:
    dispatcher, runtime, factory_calls = make(tmp_path)
    submission = SimpleNamespace(
        job=SimpleNamespace(job_id=JOB_ID, state=CorrectionJobState.QUEUED)
    )
    async with dispatcher._lock:
        with pytest.raises(CorrectionRuntimeError, match="prior generation material"):
            await dispatcher._start_planning_locked(
                submission,
                b"12345678",  # type: ignore[arg-type]
            )
    assert factory_calls == [] and runtime.planned == []


@pytest.mark.asyncio
async def test_a_failing_planning_factory_releases_the_in_memory_prior(tmp_path: Path) -> None:
    runtime = StubRuntime()

    def broken(
        _submission: Any, _source: bytes, *, prior: PriorGenerationMaterial | None = None
    ) -> CorrectionGateInvocation:
        raise RuntimeError("test-owned factory failure")

    dispatcher = DurableCorrectionDispatcher(
        runtime=runtime,  # type: ignore[arg-type]
        planning_factory=broken,
        max_concurrent_jobs=2,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    with pytest.raises(RuntimeError, match="factory failure"):
        await dispatcher.submit_in_process(envelope(), b"12345678", "actor-1", prior=prior())
    assert dispatcher._priors == {}
    assert runtime.failures == [JOB_ID]


@pytest.mark.asyncio
@pytest.mark.parametrize("substitute_prior", [False, True])
async def test_factory_cannot_discard_or_replace_the_prior(
    tmp_path: Path, substitute_prior: bool
) -> None:
    dispatcher, runtime, _ = make(tmp_path)
    material = prior()

    def wrong(
        _submission: Any, _source: bytes, *, prior: PriorGenerationMaterial | None = None
    ) -> CorrectionGateInvocation:
        assert prior is material
        return replace(
            _gate_invocation(tmp_path), prior=replace(material) if substitute_prior else None
        )

    dispatcher._planning_factory = wrong
    with pytest.raises(CorrectionRuntimeError, match="lost prior generation material"):
        await dispatcher.submit_in_process(envelope(), b"12345678", "actor-1", prior=material)
    assert runtime.failures == [JOB_ID] and runtime.planned == []
    assert dispatcher._priors == {}


@pytest.mark.asyncio
async def test_closing_the_dispatcher_drops_every_held_prior(tmp_path: Path) -> None:
    dispatcher, _runtime, _calls = make(tmp_path)
    dispatcher._priors[JOB_ID] = prior()
    dispatcher._runtime.close = lambda: asyncio.sleep(0)  # type: ignore[method-assign]
    await dispatcher.close()
    assert dispatcher._priors == {}


@pytest.mark.asyncio
async def test_wait_job_idle_waits_for_the_owner_and_the_interrupt_task(tmp_path: Path) -> None:
    dispatcher, _runtime, _calls = make(tmp_path)
    assert await dispatcher.wait_job_idle(JOB_ID) is True
    release = asyncio.Event()

    async def hold() -> None:
        await release.wait()

    owner = asyncio.ensure_future(hold())
    interrupt = asyncio.ensure_future(hold())
    dispatcher._tasks[JOB_ID] = owner
    dispatcher._interrupts[JOB_ID] = interrupt
    waiter = asyncio.ensure_future(dispatcher.wait_job_idle(JOB_ID))
    await asyncio.sleep(0.05)
    assert not waiter.done()
    release.set()
    assert await asyncio.wait_for(waiter, timeout=5) is True


@pytest.mark.asyncio
async def test_wait_job_idle_reports_a_task_that_outlives_the_shutdown_deadline(
    tmp_path: Path,
) -> None:
    dispatcher, _runtime, _calls = make(tmp_path)
    dispatcher._shutdown_timeout_seconds = 0.05
    stuck = asyncio.ensure_future(asyncio.Event().wait())
    dispatcher._tasks[JOB_ID] = stuck
    assert await dispatcher.wait_job_idle(JOB_ID) is False
    stuck.cancel()
