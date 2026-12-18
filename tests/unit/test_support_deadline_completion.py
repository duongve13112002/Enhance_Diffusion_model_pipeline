"""R3-T attempt 2: expired support must never reach a later stage's deadline.

The real assembler and the real ``CorrectionPipeline`` run with labelled SAM and editor
doubles and a logical clock. The clock jumps after the assembly's last mask work, which is
the span no earlier deadline check covered. These are CPU contract tests, not inference.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.support_assembly as assembly_module
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    SupportStatus,
)
from image_correction.correction_review_operator import fork_reviewed_child
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import CompiledEditorInstruction
from image_correction.editor_contracts import EditorResult, EditorResultStatus, EditRequest
from image_correction.masking import combine_masks
from image_correction.placement_authority import RegistryResolvedPlacement
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from tests.unit.test_reviewed_placement import integrated, packet
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask, _request
from tests.unit.test_support_preview import frozen_request

START = 100.0
SUPPORT_DEADLINE = 104.0
CANDIDATE_DEADLINE = 110.0
# Every sibling form that can return READY with an edit request.
KINDS = ("visible", "host", "placement", "global", "plural")
# Live SAM calls the assembler itself makes; plural support reads a frozen preview whose
# one call happened when the preview was created.
SAM_CALLS = {"visible": 1, "host": 1, "placement": 0, "global": 0, "plural": 1}

PlacementSupport = tuple[SupportAssemblyRequest, RegistryResolvedPlacement]


@pytest.fixture(scope="module")
def placement_support(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PlacementSupport]:
    """Real F4 decision and registry authority; labelled human/editor doubles only."""
    with pytest.MonkeyPatch.context() as patch:
        composition, fixture, _ = integrated(
            tmp_path_factory.mktemp("deadline-placement"),
            Path(__file__).resolve().parents[2],
            patch,
        )
        try:
            decision = fork_reviewed_child(
                composition,
                packet(fixture),
                reviewer_id="deadline-reviewer",
                evaluated_at=datetime.now(UTC),
            )
            child = composition.runtime.store.get_job(decision.child_job_id)
            assert child is not None
            auth = composition.registry.resolve(decision.authorization_id, actor_id=child.actor_id)
            assert auth is not None
            authority = composition.registry.resolve_placement(auth.job_id, actor_id=auth.actor_id)
            assert isinstance(authority, RegistryResolvedPlacement)
            yield auth.support_request, authority
        finally:
            asyncio.run(composition.runtime.close())


def _build(kind: str, deadline: float | None) -> tuple[SupportAssemblyRequest, SamExecutor]:
    if kind == "plural":
        request, executor, _ = frozen_request()  # type: ignore[no-untyped-call]
    else:
        executor = SamExecutor((_mask((0, 0, 4, 8) if kind == "host" else (1, 1, 5, 6)),))
        request = _request(kind)
        if kind in ("visible", "host"):
            request = _approved(request, executor)
    return replace(request, deadline_monotonic=deadline), executor


@contextmanager
def _clock_jump_after_mask_tail(now: list[float], at: float) -> Iterator[None]:
    """Move the logical clock once assembly's real mask work has run."""

    def delayed_tail(*args: Any, **kwargs: Any) -> Any:
        result = combine_masks(*args, **kwargs)
        now[0] = at
        return result

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(assembly_module, "combine_masks", delayed_tail)
        yield


def _assemble(
    kind: str,
    tail_clock: float,
    *,
    placement: PlacementSupport,
    deadline: float | None = SUPPORT_DEADLINE,
) -> tuple[CorrectionPipelineInput, SamExecutor, list[float]]:
    now = [START]
    request, executor = _build(kind, deadline)
    authority = None
    if kind == "placement":
        request = replace(placement[0], deadline_monotonic=deadline)
        authority = placement[1]
    with _clock_jump_after_mask_tail(now, tail_clock):
        work = assemble_correction_pipeline_input(
            request,
            sam_executor=executor,
            monotonic=lambda: now[0],
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            placement_authority=authority,
            host_contact_base_fraction=1.0,
        )
    assert now[0] == tail_clock  # The labelled hook fired inside the assembler.
    return work, executor, now


def _run_on_candidate_deadline(
    work: CorrectionPipelineInput, now: list[float]
) -> tuple[CorrectionPipelineResult, list[float]]:
    """Mimic the route handoff: the same work, bounded by the candidate deadline."""

    editor_clock: list[float] = []

    def editor(request: EditRequest, instruction: CompiledEditorInstruction) -> EditorResult:
        editor_clock.append(now[0])
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.CANCELLED,
            reason_codes=("synthetic_provider_cancel",),
        )

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        pytest.fail("no verifier may run in these contract tests")

    pipeline = CorrectionPipeline(
        editor=editor,
        technical_verifier=forbidden,
        visual_verifier=forbidden,
        monotonic=lambda: now[0],
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    result = pipeline.run(work.model_copy(update={"deadline_monotonic": CANDIDATE_DEADLINE}))
    return result, editor_clock


@pytest.mark.parametrize("kind", KINDS)
def test_assembly_tail_past_the_support_deadline_is_refused_before_the_editor(
    kind: str, placement_support: PlacementSupport
) -> None:
    work, executor, now = _assemble(kind, SUPPORT_DEADLINE + 1.0, placement=placement_support)

    assert work.support_status is SupportStatus.NEEDS_REVIEW
    assert work.support_reason_code == "support_deadline_expired"
    assert work.edit_request is None
    assert work.diagnostic_support_mask_png is None
    assert work.support_envelopes == ()
    assert executor.calls == SAM_CALLS[kind]
    result, editor_clock = _run_on_candidate_deadline(work, now)
    assert editor_clock == []  # Zero editor calls even though the candidate budget remains.
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.terminal_stage is PipelineStage.SUPPORT
    assert result.reason_codes == ("support_deadline_expired",)


@pytest.mark.parametrize("kind", KINDS)
def test_timely_support_keeps_the_candidate_deadline_for_the_editor(
    kind: str, placement_support: PlacementSupport
) -> None:
    work, executor, now = _assemble(kind, SUPPORT_DEADLINE - 1.0, placement=placement_support)

    assert work.support_status is SupportStatus.READY
    assert work.edit_request is not None
    assert work.deadline_monotonic == SUPPORT_DEADLINE
    assert executor.calls == SAM_CALLS[kind]
    # The editor starts after the support deadline, which only support assembly honours.
    now[0] = SUPPORT_DEADLINE + 1.0
    _, editor_clock = _run_on_candidate_deadline(work, now)
    assert editor_clock == [SUPPORT_DEADLINE + 1.0]


@pytest.mark.parametrize(
    "offset,refused",
    [(-0.001, False), (0.0, True), (0.001, True)],
)
def test_the_completion_boundary_is_inclusive(
    offset: float, refused: bool, placement_support: PlacementSupport
) -> None:
    work, _, _ = _assemble("placement", SUPPORT_DEADLINE + offset, placement=placement_support)
    assert (work.support_status is SupportStatus.NEEDS_REVIEW) is refused
    assert (work.edit_request is None) is refused


@pytest.mark.parametrize("kind", ["visible", "placement"])
def test_without_a_support_deadline_the_completion_guard_is_inactive(
    kind: str, placement_support: PlacementSupport
) -> None:
    work, _, _ = _assemble(kind, START + 1.0e6, deadline=None, placement=placement_support)
    assert work.support_status is SupportStatus.READY and work.edit_request is not None


def test_a_no_op_plan_without_an_edit_request_is_not_refused_by_the_guard() -> None:
    request = replace(_request(recommendation="unchanged"), deadline_monotonic=SUPPORT_DEADLINE)
    work = assemble_correction_pipeline_input(
        request,
        monotonic=lambda: SUPPORT_DEADLINE + 1.0,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    # No editor can run for a no-op, so there is no support budget to protect.
    assert work.support_status is SupportStatus.READY and work.edit_request is None


@given(
    kind=st.sampled_from(KINDS),
    offset=st.one_of(
        st.just(0.0),
        st.floats(min_value=-5.0, max_value=5.0, allow_nan=False, allow_infinity=False),
    ),
)
def test_property_ready_with_an_edit_request_implies_the_clock_is_before_the_deadline(
    kind: str, offset: float, placement_support: PlacementSupport
) -> None:
    tail_clock = SUPPORT_DEADLINE + offset
    work, _, now = _assemble(kind, tail_clock, placement=placement_support)
    expired = tail_clock >= SUPPORT_DEADLINE
    if work.support_status is SupportStatus.READY and work.edit_request is not None:
        assert now[0] < SUPPORT_DEADLINE
    assert (work.edit_request is None) is expired
    if expired:
        assert work.support_status is SupportStatus.NEEDS_REVIEW
        assert work.support_reason_code == "support_deadline_expired"
        _, editor_clock = _run_on_candidate_deadline(work, now)
        assert editor_clock == []


def test_a_refusal_keeps_the_bound_identity_of_the_ready_work(
    placement_support: PlacementSupport,
) -> None:
    ready, _, _ = _assemble("visible", SUPPORT_DEADLINE - 1.0, placement=placement_support)
    refused, _, _ = _assemble("visible", SUPPORT_DEADLINE + 1.0, placement=placement_support)
    for name in (
        "job_id",
        "config_sha256",
        "requirements",
        "preservation_goals",
        "requested_preservation_mode",
        "preservation_strategy",
        "deadline_monotonic",
        "support_preview_sha256",
    ):
        assert getattr(refused, name) == getattr(ready, name), name
