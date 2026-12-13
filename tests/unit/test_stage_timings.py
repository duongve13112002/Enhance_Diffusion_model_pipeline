"""Decision 305.1 (R-253): per-stage monotonic timings of a correction attempt.

Each editor and verifier call of one attempt is timed once with a monotonic clock separate
from the deadline clock, and the timings are bound into the hash-bound attempt summary.
They are observations for the method comparison report, never a gate input. CPU only: the
editor and verifiers are the pipeline suite's labelled doubles and the clock is scripted.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_correction_pipeline import editor_result, pipeline_input, technical_report, visual_report

from image_correction.candidate_coordinator import _result_summary
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineResult,
    PipelineStatus,
    StageTiming,
    _stage_seconds,
    attempt_stage_timings,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_SOURCE = ROOT / "src" / "image_correction" / "correction_pipeline.py"


def scripted(*readings: Any) -> Callable[[], Any]:
    """A test-only clock returning ``readings`` in order (then repeating the last one)."""

    values: Iterator[Any] = iter(readings)
    last: list[Any] = [readings[-1]]

    def clock() -> Any:
        with contextlib.suppress(StopIteration):
            last[0] = next(values)
        return last[0]

    return clock


def pipeline(
    clock: Callable[[], Any],
    *,
    editor: Callable[..., Any] | None = None,
    technical: Callable[..., Any] | None = None,
) -> CorrectionPipeline:
    return CorrectionPipeline(
        editor=editor or (lambda _request, _instruction: editor_result()),
        technical_verifier=technical or (lambda _request, _result: technical_report()),
        visual_verifier=lambda _request, _result, _technical, **_kwargs: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
        timing_clock=clock,
    )


def triples(result: CorrectionPipelineResult) -> list[tuple[str, float, str]]:
    return [(item.stage, item.seconds, item.outcome) for item in result.stage_timings]


def test_each_stage_call_of_a_run_is_timed_once_in_call_order() -> None:
    # Editor 0 -> 2.5 s, technical 3 -> 3.25 s, visual 4 -> 10 s.
    result = pipeline(scripted(0.0, 2.5, 3.0, 3.25, 4.0, 10.0)).run(pipeline_input())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert triples(result) == [
        ("editor", 2.5, "completed"),
        ("technical_verify", 0.25, "completed"),
        ("visual_verify", 6.0, "completed"),
    ]
    assert [(scope, item.stage) for scope, item in attempt_stage_timings(result)] == [
        ("attempt", "editor"),
        ("attempt", "technical_verify"),
        ("attempt", "visual_verify"),
    ]


def test_a_failed_stage_records_the_measured_time_and_its_outcome() -> None:
    def broken(_request: Any, _instruction: Any) -> Any:
        raise RuntimeError("labelled injected editor failure")

    result = pipeline(scripted(1.0, 4.5), editor=broken).run(pipeline_input())
    assert result.status is PipelineStatus.FAILED
    assert triples(result) == [("editor", 3.5, "failed")]


def test_a_timed_out_stage_records_the_elapsed_time_not_zero_or_the_limit() -> None:
    # Pre-mortem 5.3: the duration up to the timeout, with a timed_out outcome.
    def late(_request: Any, _instruction: Any) -> Any:
        raise TimeoutError("labelled injected editor timeout")

    result = pipeline(scripted(2.0, 12.5), editor=late).run(pipeline_input())
    assert result.status is PipelineStatus.TIMED_OUT
    assert triples(result) == [("editor", 10.5, "timed_out")]


@pytest.mark.parametrize("end", [float("nan"), float("inf"), 0.5, "not a number", None], ids=repr)
def test_a_clock_reading_without_a_finite_duration_records_nothing(end: Any) -> None:
    # Starts at 1.0: a reading that goes backwards, is not finite or not a number records
    # no timing, and the call's own result is unchanged.
    result = pipeline(scripted(1.0, end, 1.0, 1.5, 2.0, 3.0)).run(pipeline_input())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert [item.stage for item in result.stage_timings] == ["technical_verify", "visual_verify"]
    assert _stage_seconds(1.0, end) is None


def test_the_timing_clock_is_not_the_deadline_clock() -> None:
    # A timing clock far past the deadline never times the attempt out.
    deadline = time.monotonic() + 600.0
    result = pipeline(scripted(1e12, 1e12 + 1.0)).run(pipeline_input(deadline=deadline))
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.stage_timings[0].seconds == 1.0


def test_timings_never_change_the_verdict() -> None:
    # Not a gate input: the same run with other durations ends in the same result.
    slow = pipeline(scripted(0.0, 1_000.0, 1_000.0, 5_000.0, 5_000.0, 9_000.0))
    fast = pipeline(scripted(0.0, 0.001))
    first, second = slow.run(pipeline_input()), fast.run(pipeline_input())
    excluded = {"stage_timings"}
    assert first.model_dump(mode="json", exclude=excluded) == second.model_dump(
        mode="json", exclude=excluded
    )
    assert first.stage_timings != second.stage_timings


def test_a_run_without_timings_keeps_its_wire_shape() -> None:
    result = pipeline(scripted(float("nan"))).run(pipeline_input())
    assert result.stage_timings == ()
    assert "stage_timings" not in result.model_dump(mode="json")
    assert "stage_timings" not in _result_summary(result, composite_artifact_id=None)


@pytest.mark.parametrize(
    "fields",
    [
        {"stage": "planner", "seconds": 1.0, "outcome": "completed"},
        {"stage": "editor", "seconds": -0.1, "outcome": "completed"},
        {"stage": "editor", "seconds": float("inf"), "outcome": "completed"},
        {"stage": "editor", "seconds": float("nan"), "outcome": "completed"},
        {"stage": "editor", "seconds": "1.0", "outcome": "completed"},
        {"stage": "editor", "seconds": 1.0, "outcome": "passed"},
        {"stage": "editor", "seconds": 1.0, "outcome": "completed", "gate": True},
    ],
)
def test_a_stage_timing_is_a_closed_record(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        StageTiming.model_validate(fields)


def timing(stage: str, seconds: float) -> StageTiming:
    return StageTiming.model_validate({"stage": stage, "seconds": seconds, "outcome": "completed"})


def attempt(*stages: tuple[str, float], **update: Any) -> CorrectionPipelineResult:
    """A test-only result copy carrying the given timings (no validation re-run)."""

    base = pipeline(scripted(float("nan"))).run(pipeline_input())
    return base.model_copy(
        update={"stage_timings": tuple(timing(*item) for item in stages), **update}
    )


def test_a_chain_reports_every_pass_and_the_whole_check_exactly_once() -> None:
    pass_one = attempt(("editor", 1.0), ("technical_verify", 0.5), ("visual_verify", 2.0))
    pass_two = attempt(("editor", 3.0), ("visual_verify", 4.0))
    # The chain result copies its terminal (the whole check), whose own timings are only
    # the whole stages; a copied non-whole stage is never counted a second time.
    chain = attempt(
        ("editor", 3.0),
        ("whole_technical_verify", 0.25),
        ("whole_visual_verify", 5.0),
        multipass=(pass_one, pass_two),
        multipass_final_verifications=(pass_two,),
    )
    assert [(scope, item.stage, item.seconds) for scope, item in attempt_stage_timings(chain)] == [
        ("pass-1", "editor", 1.0),
        ("pass-1", "technical_verify", 0.5),
        ("pass-1", "visual_verify", 2.0),
        ("pass-2", "editor", 3.0),
        ("pass-2", "visual_verify", 4.0),
        ("whole", "whole_technical_verify", 0.25),
        ("whole", "whole_visual_verify", 5.0),
    ]


def test_each_identity_judgement_of_a_chain_is_read_once() -> None:
    # Review finding 3: a pass's identity judgement stays in the pass; each final
    # verification copies the whole check and adds only its own identity judgement; the
    # chain result copies the last of them, which is never counted a second time.
    pass_one = attempt(("editor", 1.0), ("identity_verify", 0.5))
    pass_two = attempt(("editor", 2.0))
    whole = (("whole_visual_verify", 3.0),)
    final_one = attempt(*whole, ("identity_verify", 0.75))
    final_two = attempt(*whole, ("identity_verify", 1.25))
    chain = attempt(
        *whole,
        ("identity_verify", 1.25),
        multipass=(pass_one, pass_two),
        multipass_final_verifications=(final_one, final_two),
    )
    assert [(scope, item.stage, item.seconds) for scope, item in attempt_stage_timings(chain)] == [
        ("pass-1", "editor", 1.0),
        ("pass-1", "identity_verify", 0.5),
        ("pass-2", "editor", 2.0),
        ("whole", "whole_visual_verify", 3.0),
        ("final-1", "identity_verify", 0.75),
        ("final-2", "identity_verify", 1.25),
    ]
    # A single run keeps its identity judgement in its own scope.
    single = attempt(("editor", 1.0), ("identity_verify", 2.0))
    assert [scope for scope, _ in attempt_stage_timings(single)] == ["attempt", "attempt"]


def test_rounds_inside_a_pass_are_scoped_by_their_path() -> None:
    round_one = attempt(("editor", 1.0))
    round_two = attempt(("editor", 2.0))
    pass_one = attempt(("editor", 2.0), edit_rounds=(round_one, round_two))
    chain = attempt(("whole_visual_verify", 3.0), multipass=(pass_one,))
    assert [(scope, item.seconds) for scope, item in attempt_stage_timings(chain)] == [
        ("pass-1/round-1", 1.0),
        ("pass-1/round-2", 2.0),
        ("whole", 3.0),
    ]


def test_the_summary_binds_the_timings_into_the_result_digest() -> None:
    # Pre-mortem 1.1: the timings are part of the FINAL_REPORT bytes whose digest is the
    # attempt's ``result_sha256``; a changed timing is a changed digest.
    result = pipeline(scripted(0.0, 2.5, 3.0, 3.25, 4.0, 10.0)).run(pipeline_input())
    summary = _result_summary(result, composite_artifact_id=None)
    assert summary["stage_timings"] == [
        {"scope": "attempt", "stage": "editor", "seconds": 2.5, "outcome": "completed"},
        {"scope": "attempt", "stage": "technical_verify", "seconds": 0.25, "outcome": "completed"},
        {"scope": "attempt", "stage": "visual_verify", "seconds": 6.0, "outcome": "completed"},
    ]
    other = result.model_copy(
        update={
            "stage_timings": (
                timing("editor", 2.501),
                *result.stage_timings[1:],
            )
        }
    )

    def digest(value: CorrectionPipelineResult) -> str:
        document = _result_summary(value, composite_artifact_id=None)
        return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()

    assert digest(other) != digest(result)
    nested = attempt(("whole_visual_verify", 1.0), multipass=(result,))
    document = _result_summary(nested, composite_artifact_id=None)
    # Only the top-level summary lists the attempt's timings; nested summaries do not.
    assert all("stage_timings" not in item for item in document["multipass"])
    assert [item["scope"] for item in document["stage_timings"]] == [
        "pass-1",
        "pass-1",
        "pass-1",
        "whole",
    ]


def _calls(tree: ast.AST) -> Iterator[ast.Call]:
    return (node for node in ast.walk(tree) if isinstance(node, ast.Call))


def test_stage_durations_use_a_monotonic_clock_and_never_wall_time() -> None:
    # Pre-mortem 5.1: the default timing clock is ``time.monotonic``; no wall-clock read
    # (``time.time``) exists in the pipeline module.
    tree = ast.parse(PIPELINE_SOURCE.read_text(encoding="utf-8"))
    names = {
        f"{node.func.value.id}.{node.func.attr}"
        for node in _calls(tree)
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
    }
    assert "time.time" not in names
    attributes = {
        f"{node.value.id}.{node.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
    }
    assert "time.time" not in attributes and "time.time_ns" not in attributes
    (init,) = (
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "__init__"
        and any(arg.arg == "timing_clock" for arg in node.args.kwonlyargs)
    )
    index = [arg.arg for arg in init.args.kwonlyargs].index("timing_clock")
    default = init.args.kw_defaults[index]
    assert default is not None and ast.unparse(default) == "time.monotonic"
