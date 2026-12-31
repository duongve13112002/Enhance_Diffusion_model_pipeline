"""B4a: batching and multipass plan from the kept edits and carry the drop scope.

Decisions 375-378, 384 (R-261, R-252). The composer is a labelled double that records what the
pass loop asks it to assemble; the pass planners and ``run_reference_passes`` are real.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest
from out_of_region_fixtures import BOX_A, BOX_B, BOX_C, masked_request
from test_support_assembly import _mask

from image_correction.config import CorrectionEditBatchingSettings
from image_correction.reference_pass_execution import run_reference_passes
from tests.unit.test_auto_reference_stage import _references

# The mask covers r-a and r-c; r-b (ed2) lies outside it.
USER_A_C = _mask((0, 0, 4, 8))


class StopError(Exception):
    """Raised by the composer double once the first pass was asked for."""


class ComposerDouble:
    def __init__(self, probe: tuple[str, ...] | None) -> None:
        self.probe = probe
        self.probed: list[Any] = []
        self.composed: list[tuple[Any, Any]] = []

    def region_drop(self, request: Any, **_: Any) -> tuple[str, ...] | None:
        self.probed.append(request)
        return self.probe

    def compose(self, _execution_id: str, request: Any, **kwargs: Any) -> Any:
        self.composed.append((request, kwargs.get("reference_pass")))
        raise StopError


class ArtifactStoreDouble:
    def bind_multipass_vlm_budget(self, job_id: str, *, extra_calls: int | None) -> None:
        return None


def batching(maximum: int) -> CorrectionEditBatchingSettings:
    return CorrectionEditBatchingSettings.model_validate(
        {
            "mode": "batched",
            "max_edits_per_request_by_route": {"route": maximum},
            "pass_timeout_seconds": 1.0,
        }
    )


def run(
    composer: ComposerDouble, support: Any, *, maximum: int = 1, service_id: str = "route"
) -> Any:
    references = _references(
        mode="off",
        knowledge=None,
        multipass={
            "enabled": True,
            "max_passes": 4,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 1.0,
        },
    )
    resolved: Any = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                references=references,
                review=SimpleNamespace(automatic_add=None),
                edit_batching=batching(maximum),
                preservation={service_id: SimpleNamespace(strategy="native_only")},
            ),
            execution=SimpleNamespace(max_edit_rounds=1),
        )
    )
    registry: Any = SimpleNamespace(
        resolve_placement=lambda *args, **kwargs: None, store=ArtifactStoreDouble()
    )
    authorization: Any = SimpleNamespace(
        authorization_id="authorization", job_id=support.job_id, actor_id="test-reviewer"
    )
    return run_reference_passes(
        composer=composer,  # type: ignore[arg-type]
        registry=registry,
        authorization=authorization,
        resolved=resolved,
        support=support,
        service_id=service_id,
        visual=None,  # type: ignore[arg-type]
        deadline_monotonic=time.monotonic() + 60,
        cancelled=lambda: False,
        select_transport_source=lambda *_: None,
    )


def test_a_masked_job_probes_the_drop_once_and_plans_the_chain_from_the_kept_edits() -> None:
    support, _ = masked_request(USER_A_C, count=3)
    composer = ComposerDouble(("ed2",))
    with pytest.raises(StopError):
        run(composer, support, maximum=1)
    assert len(composer.probed) == 1 and composer.probed[0].dropped_edit_ids is None
    (request, execution), *_ = composer.composed
    # The first pass is a kept edit; the dropped edit is in no pass, and the scope is declared.
    assert execution.scope.edit_ids == ("ed1",)
    assert request.dropped_edit_ids == ("ed2",)


def test_the_kept_edits_fitting_one_request_need_no_chain_after_the_drop() -> None:
    support, _ = masked_request(USER_A_C)
    composer = ComposerDouble(("ed2",))
    # Two reviewed edits exceed a maximum of one, but only one edit is left: single request.
    assert run(composer, support, maximum=1) is None
    assert composer.composed == []


def test_a_job_without_a_drop_keeps_the_full_chain_and_discovers_per_pass() -> None:
    support, _ = masked_request(_mask((0, 0, 8, 8)), count=3)
    composer = ComposerDouble(())
    with pytest.raises(StopError):
        run(composer, support, maximum=1)
    (request, execution), *_ = composer.composed
    assert execution.scope.edit_ids == ("ed1",)
    assert request.dropped_edit_ids is None


def test_a_probe_that_is_not_ready_leaves_the_single_pass_path_to_answer() -> None:
    support, _ = masked_request(USER_A_C, count=3)
    composer = ComposerDouble(None)
    assert run(composer, support, maximum=1) is None
    assert composer.composed == []


def test_a_job_without_a_mask_never_probes() -> None:
    support, _ = masked_request(None, count=3)
    composer = ComposerDouble(("ed2",))
    with pytest.raises(StopError):
        run(composer, support, maximum=1)
    assert composer.probed == []


def test_a_later_edit_round_carries_the_first_rounds_drop_scope() -> None:
    from test_out_of_region_pipeline import run as run_pipeline

    from image_correction.edit_rounds import retry_shaped, run_edit_rounds

    request, sam = masked_request(USER_A_C, count=3)
    first, seen = run_pipeline(
        request, sam, {"q1": "violated", "q2": "satisfied", "q3": "satisfied"}
    )
    assert first.dropped_edit_ids == ("ed2",) and retry_shaped(first)
    composer = ComposerDouble(None)
    store: Any = SimpleNamespace(
        add_artifact=lambda job, kind, media, data: (SimpleNamespace(artifact_id="a"), True)
    )
    registry: Any = SimpleNamespace(resolve_placement=lambda *a, **k: None, store=store)
    with pytest.raises(StopError):
        run_edit_rounds(
            first=first,
            first_binding=seen.binding,
            auto_references=None,
            composer=composer,  # type: ignore[arg-type]
            registry=registry,
            authorization=SimpleNamespace(
                authorization_id="authorization", job_id=request.job_id, actor_id="test-reviewer"
            ),  # type: ignore[arg-type]
            resolved=SimpleNamespace(
                settings=SimpleNamespace(execution=SimpleNamespace(max_edit_rounds=2))
            ),  # type: ignore[arg-type]
            support=request,
            deadline_monotonic=time.monotonic() + 60,
            cancelled=lambda: False,
            select_transport_source=lambda *_: None,
        )
    (round_request, execution), *_ = composer.composed
    # The re-edit owns the kept edit only, and it declares the same scope the first round used.
    assert execution.scope.edit_ids == ("ed1",)
    assert round_request.dropped_edit_ids == ("ed2",)


class RefusingComposerDouble(ComposerDouble):
    """Answers the unconfigured-route refusal with a prepared result, as the real runner does."""

    def __init__(self, probe: tuple[str, ...] | None, result: Any) -> None:
        super().__init__(probe)
        self.result = result

    def compose(self, _execution_id: str, request: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(runner=lambda _work: self.result, work=None)


def _refused(probe: tuple[str, ...], user_mask: bytes | None) -> Any:
    from test_out_of_region_pipeline import run as run_pipeline

    from image_correction.correction_pipeline import attempt_stage_timings

    request, sam = masked_request(user_mask, count=3)
    editor_free = run_pipeline(masked_request(USER_A_C, count=3)[0], sam, {"q1": "satisfied"})[0]
    composer = RefusingComposerDouble(probe, editor_free)
    result = run(composer, request, maximum=1, service_id="unconfigured-route")
    return result, composer, attempt_stage_timings


def test_the_region_drop_probe_is_a_timed_stage_of_the_returned_chain() -> None:
    result, composer, attempt_stage_timings = _refused(("ed2",), USER_A_C)
    assert len(composer.probed) == 1
    probes = [item for item in result.stage_timings if item.stage == "region_drop"]
    assert len(probes) == 1 and probes[0].outcome == "completed" and probes[0].seconds >= 0
    scoped = attempt_stage_timings(result)
    assert scoped[0] == ("probe", probes[0])
    # The probe is read once: not again as an attempt stage of the chain's own result.
    assert [scope for scope, item in scoped if item.stage == "region_drop"] == ["probe"]


def test_a_chain_without_a_probe_records_no_region_drop_stage() -> None:
    result, composer, _ = _refused(("ed2",), None)
    assert composer.probed == []
    assert all(item.stage != "region_drop" for item in result.stage_timings)


def test_the_fixture_boxes_match_the_mask_used_here() -> None:
    kept = {"r-a": BOX_A, "r-c": BOX_C}
    assert all(box[2] <= 4 for box in kept.values()) and BOX_B[0] >= 4
