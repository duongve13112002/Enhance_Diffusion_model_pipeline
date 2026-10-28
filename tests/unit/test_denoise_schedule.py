"""Effective denoising start for a requested strength (FLUX.2 Klein, 4-step route)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.editor_contracts import (
    DenoiseSchedule,
    RawCandidateProvenance,
    flow_match_start_step,
)

DIGEST = "a" * 64


@pytest.mark.parametrize(
    ("strength", "steps", "start", "effective"),
    [
        (0.99, 4, 0, 1.0),
        (0.8, 4, 0, 1.0),
        (0.76, 4, 0, 1.0),
        (0.75, 4, 1, 0.75),
        (0.5, 4, 2, 0.5),
        (0.25, 4, 3, 0.25),
        (0.01, 4, 3, 0.25),
        (0.8, 20, 4, 0.8),
        (0.99, 20, 0, 1.0),
    ],
)
def test_schedule_table(strength: float, steps: int, start: int, effective: float) -> None:
    schedule = DenoiseSchedule.for_request(strength, steps)
    assert schedule.start_step == start
    assert schedule.executed_steps == steps - start
    assert schedule.effective_strength == effective


def test_strengths_above_three_quarters_are_indistinguishable_at_four_steps() -> None:
    values = {flow_match_start_step(0.75 + 0.001 * i, 4) for i in range(1, 250)}
    assert values == {0}


@pytest.mark.parametrize(
    "changes",
    [
        {"start_step": 1},
        {"executed_steps": 3},
        {"effective_strength": 0.5},
        {"requested_strength": 1.0},
        {"requested_strength": 0.0},
        {"inference_steps": 0},
    ],
)
def test_schedule_refuses_inconsistent_evidence(changes: dict[str, float]) -> None:
    good = DenoiseSchedule.for_request(0.8, 4).model_dump()
    with pytest.raises(ValidationError):
        DenoiseSchedule.model_validate({**good, **changes})


def _provenance(schedule: DenoiseSchedule | None) -> RawCandidateProvenance:
    return RawCandidateProvenance(
        provenance_id="provenance-1",
        request_id="request-1",
        capability_id="flux-capability",
        raw_candidate_image_id="candidate-1",
        raw_candidate_sha256=DIGEST,
        raw_candidate_byte_count=1,
        raw_candidate_retained=True,
        denoise_schedule=schedule,
    )


def test_provenance_omits_the_field_when_absent_and_round_trips_when_present() -> None:
    # Other backends keep their serialized bytes (and so their digests) unchanged.
    assert "denoise_schedule" not in _provenance(None).model_dump()
    schedule = DenoiseSchedule.for_request(0.8, 4)
    dumped = _provenance(schedule).model_dump()
    assert dumped["denoise_schedule"]["start_step"] == 0
    assert RawCandidateProvenance.model_validate(dumped).denoise_schedule == schedule


def _installed_executed_steps(strength: float, steps: int) -> tuple[int, int]:
    diffusers = pytest.importorskip("diffusers")
    from diffusers.pipelines.flux2.pipeline_flux2_klein_inpaint import (
        Flux2KleinInpaintPipeline,
        compute_empirical_mu,
    )

    scheduler = diffusers.FlowMatchEulerDiscreteScheduler(use_dynamic_shifting=True)
    scheduler.set_timesteps(
        steps,
        device="cpu",
        sigmas=np.linspace(1.0, 1 / steps, steps),
        mu=compute_empirical_mu(image_seq_len=96 * 64 // 4, num_steps=steps),
    )
    pipeline = object.__new__(Flux2KleinInpaintPipeline)
    pipeline.scheduler = scheduler
    get_timesteps: Any = pipeline.get_timesteps
    timesteps, executed = get_timesteps(steps, strength, "cpu")
    return len(timesteps), executed


@pytest.mark.parametrize("strength", [0.1, 0.5, 0.75, 0.76, 0.8, 0.99])
def test_start_step_matches_the_installed_pipeline_at_four_steps(strength: float) -> None:
    schedule = DenoiseSchedule.for_request(strength, 4)
    assert _installed_executed_steps(strength, 4) == (
        schedule.executed_steps,
        schedule.executed_steps,
    )


@settings(max_examples=40, deadline=None)
@given(
    strength=st.floats(min_value=0.001, max_value=0.999, allow_nan=False),
    steps=st.integers(min_value=1, max_value=40),
)
def test_start_step_matches_the_installed_pipeline_for_any_strength(
    strength: float, steps: int
) -> None:
    schedule = DenoiseSchedule.for_request(strength, steps)
    assert _installed_executed_steps(strength, steps)[1] == schedule.executed_steps
    assert 1 <= schedule.executed_steps <= steps
