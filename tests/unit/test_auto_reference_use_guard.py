"""R3-A3 attempt 4 (R3-SOL-F1): one guarded accessor for every automatic-reference consumer.

Invariant (an allowlist, fail closed): automatic reference bytes reach a consumer only
through ``AutoReferenceUse.dispatch`` (``CorrectionPipeline._use`` inside the pipeline),
which checks authority, holds the job's use lease for the whole call and rechecks
afterwards. Purge stays incomplete (HTTP 409) while a lease is held, and leases never nest.

Evidence class: unit and mock_contract. A real project-local ``CorrectionJobStore``,
registry, allocation, support assembly, pipeline, composite and technical verifier run on
tiny synthetic rasters; the editor, SAM, visual verifier and identity judge are labelled
doubles. No network, model, GPU or provider call is made.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.auto_reference_execution as execution_module
import image_correction.correction_pipeline as pipeline_module
from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_execution import finalize_auto_reference_result
from image_correction.correction_composition import PipelineTechnicalVerifier
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    AutoReferenceUse,
    AutoReferenceUseNestedError,
    CorrectionJobStore,
    CorrectionJobStoreError,
    dispatch_auto_reference_use,
)
from image_correction.correction_pipeline import (
    AUTO_REFERENCE_AUTHORITY_REVOKED,
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    route_capability_preflight,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.reference_downscale import ReferenceCap
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.support.source_root import source_root
from tests.unit.auto_reference_doubles import ScriptedJudge
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_auto_references import _passed
from tests.unit.test_composite_pipeline import Editor, Visual, _profile, _strategy
from tests.unit.test_correction_pipeline import technical_report
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask


@pytest.fixture(autouse=True)
def assert_source_origin() -> None:
    """Verify the selected source in each worker, including copied-source mutants."""
    import image_correction

    assert Path(image_correction.__file__).resolve().is_relative_to(source_root())


# The attempt-4/5 taint denylist is retired; see the exact read-site gate.

# Runtime harness: a real store, registry, allocation, assembly and pipeline.

MASK_BOX = (1, 1, 5, 6)
SELECTORS = ("owner", "record_ids", "rights_policy_ids", "blob_ids")
OPERATIONS = (EditOperationKind.ADD, EditOperationKind.REPLACE)
# Every consumer of the automatic reference bytes, in dispatch order.
ORDINARY = ("preflight", "cap", "compiler", "editor", "technical", "visual", "identity")
COMPOSITE = (
    "preflight",
    "plan",
    "cap",
    "compiler",
    "editor",
    "technical",
    "technical_final",
    "visual",
    "identity",
)
STAGES = {
    "preflight": PipelineStage.PREFLIGHT,
    "plan": PipelineStage.PREFLIGHT,
    "cap": PipelineStage.PREFLIGHT,
    "compiler": PipelineStage.COMPILE,
    "editor": PipelineStage.EDIT,
    "technical": PipelineStage.TECHNICAL_VERIFY,
    "technical_final": PipelineStage.TECHNICAL_VERIFY,
    "visual": PipelineStage.VISUAL_VERIFY,
}
# A cap far above the 4x4 labelled references: the cap reader runs and resizes nothing.
REFERENCE_CAP = ReferenceCap(
    max_pixels=1024,
    size_multiple=1,
    max_decode_pixels=4096,
    max_aspect_error=0.05,
    size_policy="one_size",
)


def lease_held(store: CorrectionJobStore) -> bool:
    """Observe the job's use lease from a separate open, as a concurrent purge would."""

    try:
        with store._auto_reference_lease("job-1"):
            return False
    except AutoReferencePurgeError:
        return True


@dataclass
class Recorder:
    """Wraps every consumer; optionally revokes inside one, or after one at a stage boundary."""

    store: CorrectionJobStore
    revoke: Callable[[], None]
    during: str | None = None
    after: str | None = None
    entered: list[str] = field(default_factory=list)
    revoked: bool = False
    pending: bool = False

    def wrap(self, stage: str, consumer: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            # The invariant itself: bytes reach a consumer only before revocation and
            # only while the job's use lease is held.
            assert self.store.auto_reference_purge_state("job-1") == "none", stage
            assert lease_held(self.store), stage
            self.entered.append(stage)
            if self.during == stage and not self.revoked:
                with pytest.raises(AutoReferencePurgeError, match="active"):
                    self.revoke()
                assert self.store.auto_reference_purge_state("job-1") == "started"
                self.revoked = True
            try:
                return consumer(*args, **kwargs)
            finally:
                if self.after == stage:
                    self.pending = True

        return call

    def control(self) -> bool:
        """The pipeline's cancellation predicate, used as a lease-free stage boundary."""

        if self.pending and not lease_held(self.store):
            self.pending = False
            self.revoke()
            assert self.store.auto_reference_purge_state("job-1") == "completed"
            self.revoked = True
        return False


@dataclass
class Attempt:
    stored: Stored
    support: Any
    prepared: Any
    work: CorrectionPipelineInput
    composite: bool

    @property
    def order(self) -> tuple[str, ...]:
        return COMPOSITE if self.composite else ORDINARY


def attempt_for(root: Path, operation: EditOperationKind, *, composite: bool) -> Attempt:
    executor = SamExecutor((_mask(MASK_BOX),))
    support = _support(operation)
    if operation is EditOperationKind.REPLACE:
        support = _approved(support, executor)
    verdict = "mismatch" if operation is EditOperationKind.REPLACE else "absent"
    stored = Stored(root, support, verdict=verdict)
    routed, prepared = _prepare(stored, support, _resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=_strategy() if composite else NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.auto_reference_assignments and prepared.use is not None
    return Attempt(stored, routed, prepared, work, composite)


def bound_technical(request: Any, result: Any, **_kwargs: Any) -> Any:
    """Labelled double: a passing technical report bound to this source and candidate."""

    assert result.candidate is not None
    return technical_report().model_copy(
        update={
            "source_sha256": request.source.descriptor.sha256,
            "candidate_sha256": result.candidate.descriptor.sha256,
        }
    )


@contextmanager
def library_readers(recorder: Recorder) -> Iterator[None]:
    with ExitStack() as stack:
        for name, stage in (("plan_sent_edit", "plan"), ("cap_request_references", "cap")):
            original = getattr(pipeline_module, name)
            stack.enter_context(
                mock.patch.object(pipeline_module, name, recorder.wrap(stage, original))
            )
        yield


def run_attempt(
    attempt: Attempt, recorder: Recorder
) -> tuple[CorrectionPipelineResult, CorrectionPipelineResult | AutoReferenceRevokedError]:
    strategy = _strategy() if attempt.composite else NATIVE_ONLY_PRESERVATION
    technical = PipelineTechnicalVerifier(_profile(strategy)) if attempt.composite else None
    editor = Editor()

    def technical_stage(*args: Any, **kwargs: Any) -> Any:
        stage = "technical_final" if kwargs.get("final_candidate") is not None else "technical"
        verifier = bound_technical if technical is None else technical
        return recorder.wrap(stage, verifier)(*args, **kwargs)

    pipeline = CorrectionPipeline(
        auto_reference_store=attempt.stored.store,
        editor=recorder.wrap("editor", lambda request, _instruction: editor(request)),
        technical_verifier=technical_stage,
        visual_verifier=recorder.wrap("visual", Visual(attempt.work)),
        preservation=strategy,
        capability_preflight=recorder.wrap("preflight", route_capability_preflight(None)),
        compiler=recorder.wrap("compiler", compile_edit_instruction),
        cancel_requested=recorder.control,
        reference_cap=REFERENCE_CAP,
    )
    with library_readers(recorder):
        result = pipeline.run(attempt.work)
    # The lease-free gap between the pipeline and the identity dispatch.
    recorder.control()
    try:
        final = finalize_auto_reference_result(
            result,
            attempt.prepared,
            registry=attempt.stored.registry,
            authorization=attempt.stored.authorization,
            resolved=_resolved(),
            support=attempt.support,
            judge=recorder.wrap("identity", ScriptedJudge(default="match")),
            owner_run_id="job-1.auto-reference-identity",
            deadline_monotonic=float("inf"),
        )
    except AutoReferenceRevokedError as error:
        return result, error
    return result, final


def check_revoked_attempt(
    attempt: Attempt,
    recorder: Recorder,
    result: CorrectionPipelineResult,
    final: CorrectionPipelineResult | AutoReferenceRevokedError,
) -> None:
    assert recorder.revoked, (
        f"pipeline={result.status.value}/{result.terminal_stage.value} "
        f"reasons={result.reason_codes}; entered={recorder.entered}; "
        f"during={recorder.during}; after={recorder.after}; final={type(final).__name__}"
    )
    if recorder.during is not None:
        # Nothing was dispatched after the consumer that was active at revocation.
        assert recorder.entered[-1] == recorder.during
        stop = recorder.during
    else:
        stop = next(stage for stage in attempt.order if stage not in recorder.entered)
    if stop in STAGES:
        assert result.status is PipelineStatus.FAILED
        assert result.reason_codes == (AUTO_REFERENCE_AUTHORITY_REVOKED,)
        assert result.terminal_stage is STAGES[stop]
        # The invalidated stage left no candidate, report or composite behind.
        assert result.editor_result is None and result.technical_report is None
        assert result.visual_report is None and result.composite is None
    else:
        # Every pipeline consumer had returned; the identity dispatch is refused instead.
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert isinstance(final, AutoReferenceRevokedError)
    store = attempt.stored.store
    if store.auto_reference_purge_state("job-1") == "started":
        # Every lease drained with the attempt, so the refused purge now completes.
        store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert store.auto_reference_purge_state("job-1") == "completed"
    assert not lease_held(store)


@pytest.mark.parametrize("composite", [False, True], ids=["ordinary", "composite"])
@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_every_reference_consumer_runs_inside_one_dispatch(
    tmp_path: Path, operation: EditOperationKind, composite: bool
) -> None:
    attempt = attempt_for(tmp_path, operation, composite=composite)
    recorder = Recorder(attempt.stored.store, lambda: None)
    result, final = run_attempt(attempt, recorder)
    assert recorder.entered == list(attempt.order)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert isinstance(final, CorrectionPipelineResult)
    assert final.auto_references is not None and final.auto_references.identity_calls == 1
    assert attempt.stored.store.auto_reference_purge_state("job-1") == "none"
    assert not lease_held(attempt.stored.store)


@pytest.mark.parametrize("composite", [False, True], ids=["ordinary", "composite"])
@pytest.mark.parametrize("timing", ["before_visual", "active_visual"])
@pytest.mark.parametrize("selector", SELECTORS)
@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_revoked_references_never_reach_visual_verification(
    tmp_path: Path,
    operation: EditOperationKind,
    selector: str,
    timing: str,
    composite: bool,
) -> None:
    """The 16 reproduced R3-SOL-F1 combinations, on the ordinary and composite branches."""

    attempt = attempt_for(tmp_path, operation, composite=composite)
    last_technical = "technical_final" if composite else "technical"
    recorder = Recorder(
        attempt.stored.store,
        lambda: revoke(attempt.stored, selector),
        during="visual" if timing == "active_visual" else None,
        after=last_technical if timing == "before_visual" else None,
    )
    result, final = run_attempt(attempt, recorder)
    assert recorder.entered.count("visual") == (timing == "active_visual")
    assert result.terminal_stage is PipelineStage.VISUAL_VERIFY
    check_revoked_attempt(attempt, recorder, result, final)


def revocation_points(composite: bool) -> list[tuple[str, str]]:
    """Every interleaving point: inside each consumer, or in each lease-free gap."""

    order = COMPOSITE if composite else ORDINARY
    points = [("during", stage) for stage in order]
    return points + [("after", stage) for stage in ("prepare", *order[:-1])]


def run_revocation(
    root: Path,
    operation: EditOperationKind,
    selector: str,
    composite: bool,
    point: tuple[str, str],
) -> None:
    mode, stage = point
    attempt = attempt_for(root, operation, composite=composite)
    recorder = Recorder(
        attempt.stored.store,
        lambda: revoke(attempt.stored, selector),
        during=stage if mode == "during" else None,
        after=stage if mode == "after" else None,
    )
    # A revocation right after preparation lands at the first (PLAN) boundary check.
    recorder.pending = stage == "prepare"
    result, final = run_attempt(attempt, recorder)
    check_revoked_attempt(attempt, recorder, result, final)


EVERY_POINT = [
    (composite, point) for composite in (False, True) for point in revocation_points(composite)
]


@pytest.mark.parametrize(
    ("index", "composite", "point"),
    [(index, *item) for index, item in enumerate(EVERY_POINT)],
    ids=[
        f"{'composite' if composite else 'ordinary'}-{mode}-{stage}"
        for composite, (mode, stage) in EVERY_POINT
    ],
)
def test_every_revocation_point_is_refused(
    tmp_path: Path, index: int, composite: bool, point: tuple[str, str]
) -> None:
    """Deterministic sweep of every point; selectors and operations rotate across it."""

    operation = OPERATIONS[index % len(OPERATIONS)]
    selector = SELECTORS[index % len(SELECTORS)]
    run_revocation(tmp_path, operation, selector, composite, point)


def test_revocation_interleavings_never_dispatch_revoked_bytes(tmp_path: Path) -> None:
    counter = itertools.count()

    @settings(max_examples=24)
    @given(
        operation=st.sampled_from(OPERATIONS),
        selector=st.sampled_from(SELECTORS),
        composite=st.booleans(),
        data=st.data(),
    )
    def check(
        operation: EditOperationKind, selector: str, composite: bool, data: st.DataObject
    ) -> None:
        point = data.draw(st.sampled_from(revocation_points(composite)))
        root = tmp_path / f"example-{next(counter)}"
        run_revocation(root, operation, selector, composite, point)

    check()


def test_dispatch_never_nests_or_waits(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    use = prepared.use
    assert isinstance(use, AutoReferenceUse)

    def outer() -> str:
        with pytest.raises(AutoReferenceUseNestedError):
            use.dispatch(pytest.fail, "a nested dispatch must not run")
        # A second accessor for the job meets the held lease: refused, never blocked.
        material = stored.registry.auto_reference_material(stored.authorization)
        assert material is not None
        other = stored.registry.auto_reference_use(stored.authorization, material)
        assert other is not None and other is not use
        with pytest.raises(AutoReferenceRevokedError, match="unavailable"):
            other.dispatch(pytest.fail, "a second lease must not be taken")
        return "outer"

    assert use.dispatch(outer) == "outer"
    assert use.dispatch(lambda: "released") == "released"
    assert stored.store.auto_reference_purge_state("job-1") == "none"


def test_a_failed_consumer_is_invalidated_by_a_revocation(tmp_path: Path) -> None:
    failure = RuntimeError("test-owned consumer failure")

    def fail() -> None:
        raise failure

    support = _support()
    kept = Stored(tmp_path / "kept", support)
    _, prepared = _prepare(kept, support, _resolved())
    with pytest.raises(RuntimeError) as unchanged:
        prepared.use.dispatch(fail)
    assert unchanged.value is failure

    revoked = Stored(tmp_path / "revoked", support)
    _, prepared = _prepare(revoked, support, _resolved())

    def revoke_then_fail() -> None:
        with pytest.raises(AutoReferencePurgeError, match="active"):
            revoke(revoked)
        raise failure

    with pytest.raises(AutoReferenceRevokedError) as invalidated:
        prepared.use.dispatch(revoke_then_fail)
    assert invalidated.value.__cause__ is failure
    revoked.store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert revoked.store.auto_reference_purge_state("job-1") == "completed"


def test_identity_split_calls_stop_once_a_revocation_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One dispatch covers every split identity call; none follows a committed revocation."""

    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    sent: list[int] = []

    def judge(**kwargs: Any) -> tuple[str, str]:
        sent.append(len(kwargs["images"]))
        with pytest.raises(AutoReferencePurgeError, match="active"):
            revoke(stored)
        return "{}", hashlib.sha256(b"{}").hexdigest()

    def split_finalize(result: Any, _prepared: Any, *, judge: Any, **_kwargs: Any) -> Any:
        # Labelled double for ``finalize_result``: a judgement split into two calls.
        for _ in range(2):
            judge(
                system_text="system",
                user_text="user",
                images=(),
                owner_run_id="job-1.auto-reference-identity",
                response_schema={},
            )
        return result

    monkeypatch.setattr(execution_module, "finalize_result", split_finalize)
    with pytest.raises(AutoReferenceRevokedError):
        finalize_auto_reference_result(
            _passed(),
            prepared,
            registry=stored.registry,
            authorization=stored.authorization,
            resolved=_resolved(),
            support=support,
            judge=judge,
            owner_run_id="job-1.auto-reference-identity",
            deadline_monotonic=float("inf"),
        )
    assert sent == [0]


def test_lost_authority_ends_the_identity_judgement() -> None:
    from image_correction.auto_reference_audit import run_identity_judgement
    from tests.unit.test_auto_reference_audit import CANDIDATE, _items

    calls: list[str] = []

    def judge(**kwargs: Any) -> tuple[str, str]:
        calls.append(kwargs["user_text"])
        raise AutoReferenceRevokedError("test-owned revocation")

    with pytest.raises(AutoReferenceRevokedError):
        run_identity_judgement(
            judge,
            candidate=CANDIDATE,
            items=_items(2),
            max_references_per_call=1,
            max_extra_calls=1,
            owner_run_id="job-1.identity",
        )
    # A revocation is never one more failed call: the second group is not sent.
    assert len(calls) == 1


def test_the_accessor_refuses_missing_or_foreign_authority(tmp_path: Path) -> None:
    assert dispatch_auto_reference_use(None, False, lambda value: value, "unchanged") == "unchanged"
    with pytest.raises(AutoReferenceRevokedError, match="missing"):
        dispatch_auto_reference_use(None, True, pytest.fail, "must not run")
    with pytest.raises(AutoReferenceRevokedError, match="invalid"):
        dispatch_auto_reference_use(cast(Any, object()), True, pytest.fail, "must not run")
    support = _support()
    with pytest.raises(ValueError, match="use authority is invalid"):
        replace(support, auto_reference_use=cast(Any, lambda: None))
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    use = prepared.use
    assert isinstance(use, AutoReferenceUse)
    with pytest.raises(AutoReferenceRevokedError, match="not registry minted"):
        AutoReferenceUse(stored.registry, _key=object())
    # The Gemini route copies the input with a new request id; the authority follows the
    # copy, and only a rebuild from public fields loses it.
    executor = SamExecutor((_mask(MASK_BOX),))
    replace_support = _approved(_support(EditOperationKind.REPLACE), executor)
    replaced = Stored(tmp_path / "replace", replace_support, verdict="mismatch")
    routed, prepared = _prepare(replaced, replace_support, _resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is not None
    copied = work.model_copy(
        update={"edit_request": work.edit_request.model_copy(update={"request_id": "other"})}
    )
    assert copied._auto_reference_use is prepared.use
    rebuilt = CorrectionPipelineInput(
        **{name: getattr(work, name) for name in type(work).model_fields}
    )
    assert rebuilt._auto_reference_use is None


@pytest.mark.asyncio
async def test_http_revocation_is_409_while_a_consumer_is_active(tmp_path: Path) -> None:
    import httpx

    from image_correction.correction_jobs_api import create_correction_jobs_app
    from tests.unit.test_correction_jobs_api import api_limits, authorize
    from tests.unit.test_correction_runtime import composed_runtime

    # This legacy helper derives its root from the .tmp/tests/<case> layout.
    runtime_path = tmp_path / ".tmp" / "tests" / "runtime"
    runtime_path.mkdir(parents=True)
    runtime = composed_runtime(runtime_path)
    stored = Stored(tmp_path / "authority", _support())
    _, prepared = _prepare(stored, _support(), _resolved())
    runtime._store = stored.store
    job = stored.store.get_job("job-1")
    assert job is not None
    blob = next(
        a
        for a in stored.store.artifacts_for_job(job.job_id)
        if a.kind.value == "auto_reference_image"
    )
    blob_path = runtime.store._artifact_root / blob.relative_path
    use = prepared.use
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=authorize,
    )
    entered = threading.Event()
    release = threading.Event()

    def consumer() -> str:
        entered.set()
        assert release.wait(15)
        return "returned"

    url = f"/v1/correction/jobs/{job.job_id}/automatic-references/revoke"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(use.dispatch, consumer)
            try:
                assert await asyncio.to_thread(entered.wait, 15)
                busy = await client.post(
                    url, headers={"x-actor": job.actor_id}, json={"expected_etag": job.etag}
                )
                assert busy.status_code == 409
                assert busy.json() == {"error": "auto_reference_revocation_incomplete"}
                assert runtime.store.auto_reference_purge_state(job.job_id) == "started"
                # Reads are refused at once; the bytes stay until the consumer returns.
                assert blob_path.exists()
                with pytest.raises(CorrectionJobStoreError, match="purged"):
                    runtime.store.read_artifact(blob.artifact_id)
            finally:
                release.set()
            with pytest.raises(AutoReferenceRevokedError):
                future.result(timeout=15)
        current = runtime.store.get_job(job.job_id)
        assert current is not None
        drained = await client.post(
            url, headers={"x-actor": job.actor_id}, json={"expected_etag": current.etag}
        )
        assert drained.status_code == 204
    assert runtime.store.auto_reference_purge_state(job.job_id) == "completed"
    assert not blob_path.exists()
