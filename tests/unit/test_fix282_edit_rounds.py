"""Decision 282c same-editor rounds: real assembly/pipeline; labelled editor and VLM doubles."""

from __future__ import annotations

import functools
import hashlib
import io
import time
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.edit_rounds as edit_rounds
import image_correction.support_assembly as assembly
from image_correction.audit_plan import RegionKind
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
)
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_rounds import (
    RETRYABLE_REASON_CODES,
    ROUND_SCOPE_UNSUPPORTED,
    ROUNDS_NOT_APPLICABLE_RESIZED,
    effective_edit_rounds,
    round_scope,
    round_skip_reason,
    run_edit_rounds,
)
from image_correction.editor_contracts import ReferenceSupport
from image_correction.reference_pass_execution import _is_local_pass
from image_correction.support_assembly import policy_sha256
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_reference_pass_execution import (
    EditorDouble,
    VisualDouble,
    _automatic_add,
    _two_reference_route,
    execute,
    support_request,
)
from tests.unit.test_support_assembly import SOURCE_SHA

# Multipass modes: sequential object passes (282b) and reference-overflow passes.
_MODES = ("sequential", "overflow")


class MissingEditDouble(EditorDouble):
    """Labelled editor double that leaves ``ed2`` undone for its first ``misses`` calls."""

    def __init__(self, *, misses: int = 1) -> None:
        super().__init__()
        self.misses = misses

    def __call__(self, request: Any, instruction: Any) -> Any:
        result = super().__call__(request, instruction)
        if len(self.requests) > self.misses or result.candidate is None:
            return result
        # Restore the ``ed2`` area from the request source: the "missing part".
        with (
            Image.open(io.BytesIO(request.source.data)) as source,
            Image.open(io.BytesIO(result.candidate.data)) as candidate,
        ):
            pixels = candidate.convert("RGB")
            pixels.paste(source.convert("RGB").crop((5, 5, 8, 8)), (5, 5))
        out = io.BytesIO()
        pixels.save(out, format="PNG")
        data = out.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        candidate_payload = result.candidate.model_copy(
            update={
                "descriptor": result.candidate.descriptor.model_copy(
                    update={"sha256": digest, "byte_count": len(data)}
                ),
                "data": data,
            }
        )
        assert result.provenance is not None
        return result.model_copy(
            update={
                "candidate": candidate_payload,
                "provenance": result.provenance.model_copy(
                    update={"raw_candidate_sha256": digest, "raw_candidate_byte_count": len(data)}
                ),
            }
        )


def _support(*, request_rounds: int | None = None) -> Any:
    base = support_request()
    capabilities = base.capabilities.model_copy(
        update={"max_reference_images": 2, "reference_support": ReferenceSupport.MULTIPLE}
    )
    policy = base.policy.model_copy(update={"max_edit_rounds": request_rounds})
    evidence = replace(base.evidence, policy_sha256=policy_sha256(policy))
    return replace(base, capabilities=capabilities, policy=policy, evidence=evidence)


class StoreDouble:
    """Test-owned in-memory artifact recording, not a durable service claim."""

    def __init__(self) -> None:
        self.records: list[Any] = []

    def add_artifact(self, job_id: Any, kind: Any, media_type: Any, data: Any) -> Any:
        self.records.append((job_id, kind, media_type, data))
        return SimpleNamespace(artifact_id=hashlib.sha256(data).hexdigest()), True


def run(
    monkeypatch: Any,
    *,
    deployment_rounds: int = 2,
    request_rounds: int | None = None,
    editor: Any = None,
    visual: Any = None,
    composite: bool = True,
    auto_references: Any = None,
    cancel_after_first: bool = False,
    deadline_seconds: float = 30.0,
    on_select_source: Callable[[float], None] | None = None,
    single_pass_user_references: bool = False,
) -> Any:
    support = _support(request_rounds=request_rounds)
    real_preflight = assembly._preflight

    def admission(request: Any, strategy: Any, *, placement_authority: Any = None) -> Any:
        if request.capabilities is None:
            return real_preflight(request, strategy, placement_authority=placement_authority)
        return None

    # Labelled placement-approval double; the F4 registry gate has its own tests.
    monkeypatch.setattr(assembly, "_preflight", admission)
    editor, visual = editor or MissingEditDouble(), visual or VisualDouble()
    strategy = replace(_strategy(), max_image_pixels=64) if composite else NATIVE_ONLY_PRESERVATION
    profile = TechnicalVerificationProfile(
        preservation_metric=None,
        fixed_canvas_width=None,
        fixed_canvas_height=None,
        max_outside_support_change_ratio=0.0,
        max_protected_change_ratio=0.0,
        pixel_change_threshold=0,
        max_candidate_bytes=1 << 20,
        max_image_pixels=64,
        preservation=strategy,
        outside_support_mode="gate",
    )
    route = CorrectionEditorRoute(
        capabilities=support.capabilities,
        editor=editor,
        technical_profile=profile,
        visual_verifier=visual,
        cancel_and_cleanup=lambda: None,
        verify_with_diagnostic_support=True,
    )
    composer = ReviewedCorrectionComposer(
        route_resolver=lambda _: route, host_contact_base_fraction=None
    )
    resolved: Any = SimpleNamespace(
        settings=SimpleNamespace(execution=SimpleNamespace(max_edit_rounds=deployment_rounds))
    )
    authorization: Any = SimpleNamespace(
        authorization_id="authorization", job_id=support.job_id, actor_id="test-reviewer"
    )
    registry: Any = SimpleNamespace(
        resolve_placement=lambda *args, **kwargs: None, store=StoreDouble()
    )
    cancellation = [False]
    sources: list[str] = []

    def select_source(source: bytes, deadline: float) -> None:
        sources.append(hashlib.sha256(source).hexdigest())
        if on_select_source is not None:
            on_select_source(deadline)

    deadline = time.monotonic() + deadline_seconds
    binding = composer.compose(
        "authorization", support, external_cancel_requested=lambda: cancellation[0]
    )
    first = binding.runner(binding.work.model_copy(update={"deadline_monotonic": deadline}))
    cancellation[0] = cancel_after_first
    result = run_edit_rounds(
        first=first,
        first_binding=binding,
        auto_references=auto_references,
        composer=composer,
        registry=registry,
        authorization=authorization,
        resolved=resolved,
        support=support,
        deadline_monotonic=deadline,
        cancelled=lambda: cancellation[0],
        select_transport_source=select_source,
        single_pass_user_references=single_pass_user_references,
    )
    return SimpleNamespace(
        result=result,
        first=first,
        binding=binding,
        support=support,
        editor=editor,
        visual=visual,
        sources=sources,
        store=registry.store,
    )


@pytest.mark.parametrize("composite", [True, False])
def test_failed_edit_is_re_edited_alone_from_previous_final_and_whole_verified(
    monkeypatch: Any, composite: bool
) -> None:
    run_ = run(monkeypatch, composite=composite)
    first, result = run_.first, run_.result
    assert first.status is PipelineStatus.NOT_COMPLETED
    assert set(first.reason_codes) == RETRYABLE_REASON_CODES
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(run_.editor.requests) == len(result.edit_rounds) == 2
    first_request, second_request = run_.editor.requests
    assert {item.edit_id for item in first_request.edits} == {"ed1", "ed2"}
    assert [item.edit_id for item in second_request.edits] == ["ed2"]
    assert [item.reference_id for item in second_request.references] == ["ref2"]
    # The round starts from the previous final; preservation stays against the original.
    assert second_request.source.descriptor.sha256 == first.final_candidate.descriptor.sha256
    assert run_.sources == [first.final_candidate.descriptor.sha256]
    assert result.edit_rounds[1].reference_pass.object_id == "edit-round-2"
    assert all(item.technical_report.source_sha256 == SOURCE_SHA for item in result.edit_rounds)
    # Round-1 verification, the round-2 verification and one whole-request verification.
    assert [suffix for _, suffix in run_.visual.calls][1:] == ["pass-2", "whole-2"]
    assert all(source == SOURCE_SHA for source, _ in run_.visual.calls)
    assert run_.visual.whole_reference_ids == ("ref1", "ref2")
    assert result.final_candidate.descriptor.sha256 == (
        result.edit_rounds[-1].final_candidate.descriptor.sha256
    )
    with Image.open(io.BytesIO(result.final_candidate.data)) as final:
        rgb = final.convert("RGB")
        assert rgb.getpixel((1, 1))[0] == 200 and rgb.getpixel((6, 6))[1] == 200
    # Each round is retained before the next dispatch.
    assert sum(row[1].value == "final_report" for row in run_.store.records) == 3


def test_exhausted_rounds_stay_not_completed_and_name_the_exhaustion(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, deployment_rounds=3, editor=MissingEditDouble(misses=10))
    result = run_.result
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert "edit_rounds_exhausted" in result.reason_codes
    assert len(run_.editor.requests) == len(result.edit_rounds) == 3
    assert [[item.edit_id for item in request.edits] for request in run_.editor.requests[1:]] == [
        ["ed2"],
        ["ed2"],
    ]
    assert [item.reference_pass.object_id for item in result.edit_rounds[1:]] == [
        "edit-round-2",
        "edit-round-3",
    ]
    assert "whole-" not in "".join(suffix for _, suffix in run_.visual.calls)


def test_approved_user_roster_cannot_be_reused_for_a_second_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_ = run(monkeypatch, single_pass_user_references=True)
    assert run_.first.status is PipelineStatus.NOT_COMPLETED
    assert set(run_.first.reason_codes) == RETRYABLE_REASON_CODES
    assert round_scope(run_.first, run_.binding, run_.support, 2) is not None
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert ROUND_SCOPE_UNSUPPORTED in run_.result.reason_codes
    assert len(run_.editor.requests) == 1
    assert not run_.sources and not run_.result.edit_rounds


@pytest.mark.parametrize(
    ("deployment", "requested", "editor_calls"),
    [(3, None, 3), (3, 1, 1), (3, 2, 2), (1, None, 1)],
)
def test_request_rounds_are_honoured_below_the_deployment_maximum(
    monkeypatch: Any, deployment: int, requested: int | None, editor_calls: int
) -> None:
    run_ = run(
        monkeypatch,
        deployment_rounds=deployment,
        request_rounds=requested,
        editor=MissingEditDouble(misses=10),
    )
    assert len(run_.editor.requests) == editor_calls
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert len(run_.result.edit_rounds) == (0 if editor_calls == 1 else editor_calls)
    assert ("edit_rounds_exhausted" in run_.result.reason_codes) == (editor_calls > 1)


def test_request_rounds_above_the_deployment_maximum_are_refused() -> None:
    resolved: Any = SimpleNamespace(
        settings=SimpleNamespace(execution=SimpleNamespace(max_edit_rounds=2))
    )
    assert effective_edit_rounds(_support(request_rounds=None), resolved) == 2
    assert effective_edit_rounds(_support(request_rounds=1), resolved) == 1
    with pytest.raises(ValueError, match="exceeds the deployment maximum"):
        effective_edit_rounds(_support(request_rounds=3), resolved)


def test_unverifiable_outcome_is_not_re_edited(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, visual=VisualDouble(unknown=True))
    assert run_.result.status is PipelineStatus.NEEDS_REVIEW
    assert len(run_.editor.requests) == 1 and not run_.result.edit_rounds


def test_automatic_references_refuse_rounds_visibly(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, auto_references=object())
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert "edit_round_scope_unsupported" in run_.result.reason_codes
    assert len(run_.editor.requests) == 1


def test_cancellation_between_rounds_stops_before_the_next_editor(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, cancel_after_first=True)
    assert run_.result.status is PipelineStatus.CANCELLED
    assert run_.result.reason_codes == ("edit_rounds_cancelled",)
    assert len(run_.editor.requests) == 1 and not run_.result.edit_rounds


def test_expired_deadline_stops_without_another_editor_call(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, deadline_seconds=0.0)
    assert len(run_.editor.requests) <= 1
    assert run_.result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS


@pytest.mark.parametrize("remaining", [-1.0, 0.0, 0.25, 5.0])
def test_round_support_budget_is_checked_after_source_selection(
    monkeypatch: pytest.MonkeyPatch, remaining: float
) -> None:
    clock = SimpleNamespace(monotonic=time.monotonic)
    monkeypatch.setattr(edit_rounds, "time", clock)
    compose = ReviewedCorrectionComposer.compose
    support_timeouts: list[float] = []

    def record_compose(self: Any, authorization_id: str, request: Any, **kwargs: Any) -> Any:
        support_timeouts.append(request.sam_timeout_seconds)
        return compose(self, authorization_id, request, **kwargs)

    def select_source(deadline: float) -> None:
        clock.monotonic = lambda: deadline - remaining

    monkeypatch.setattr(ReviewedCorrectionComposer, "compose", record_compose)
    run_ = run(monkeypatch, on_select_source=select_source)
    assert run_.sources == [run_.first.final_candidate.descriptor.sha256]
    support_timeout = run_.support.sam_timeout_seconds
    if remaining <= 0:
        assert run_.result.status is PipelineStatus.NOT_COMPLETED
        assert set(run_.result.reason_codes) == RETRYABLE_REASON_CODES | {
            "edit_rounds_deadline_unavailable"
        }
        assert run_.result.final_candidate == run_.first.final_candidate
        assert support_timeouts == [support_timeout]
        assert len(run_.editor.requests) == len(run_.visual.calls) == 1
    else:
        assert support_timeouts == [support_timeout, min(support_timeout, remaining)]
        assert run_.result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS


def test_whole_request_failure_after_a_passing_round_never_passes(monkeypatch: Any) -> None:
    run_ = run(monkeypatch, visual=VisualDouble(fail_whole=True))
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert run_.result.edit_rounds[-1].status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(run_.editor.requests) == 2
    # RR2: the loop owns no scope for a whole-request failure, and says so.
    assert ROUND_SCOPE_UNSUPPORTED in run_.result.reason_codes


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("rounds", [1, 2])
def test_multipass_whole_request_failure_names_the_skip_only_with_rounds(
    monkeypatch: Any, mode: str, rounds: int
) -> None:
    result, editor, *_ = _sequential(
        monkeypatch,
        editor=EditorDouble(),
        rounds=rounds,
        mode=mode,
        visual=VisualDouble(fail_whole=True),
    )
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert len(editor.requests) == 2 and not result.multipass_whole_verified
    assert (ROUND_SCOPE_UNSUPPORTED in result.reason_codes) == (rounds > 1)


def test_round_chain_validator_rejects_tampered_evidence(monkeypatch: Any) -> None:
    result = run(monkeypatch).result
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    first, second = result.edit_rounds
    with pytest.raises(ValueError, match="two or more rounds"):
        CorrectionPipelineResult(**(fields | {"edit_rounds": (second,)}))
    with pytest.raises(ValueError, match="scope differs from its ordinal"):
        CorrectionPipelineResult(**(fields | {"edit_rounds": (second, first)}))
    with pytest.raises(ValueError, match="flat and job-bound"):
        CorrectionPipelineResult(
            **(fields | {"edit_rounds": (first, second.model_copy(update={"job_id": "job-2"}))})
        )
    tampered = second.model_copy(
        update={
            "technical_report": second.technical_report.model_copy(
                update={"source_sha256": "e" * 64}
            )
        }
    )
    with pytest.raises(ValueError, match="technical preservation source differs"):
        CorrectionPipelineResult(**(fields | {"edit_rounds": (first, tampered)}))
    first_terminal = {
        name: getattr(first, name)
        for name in (
            "status",
            "reason_codes",
            "compiled_instruction",
            "editor_result",
            "technical_report",
            "visual_report",
            "final_decision",
            "composite",
            "sent_references",
        )
    }
    with pytest.raises(ValueError, match="terminal candidate differs"):
        CorrectionPipelineResult(**(fields | first_terminal))
    with pytest.raises(ValueError, match="whole-request verification"):
        CorrectionPipelineResult(
            **(
                fields
                | {
                    "visual_report": second.visual_report.model_copy(
                        update={
                            "provenance": second.visual_report.provenance.model_copy(
                                update={"source_sha256": "d" * 64}
                            )
                        }
                    )
                }
            )
        )
    unscoped_first = first.model_copy(update={"compiled_instruction": None})
    with pytest.raises(ValueError, match="compiled source is missing"):
        CorrectionPipelineResult(**(fields | {"edit_rounds": (unscoped_first, second)}))


@functools.cache
def _eligible() -> Any:
    with pytest.MonkeyPatch.context() as monkeypatch:
        return run(monkeypatch, deployment_rounds=1)


_OTHER_CODES = (
    "mandatory_preservation_failed",
    "blocking_new_issue",
    "technical_candidate_rejected",
    "visual_verification_missing",
    "structural_verification_changed",
    "multipass_partial_candidate",
)


@given(
    retryable=st.sets(st.sampled_from(sorted(RETRYABLE_REASON_CODES))),
    others=st.sets(st.sampled_from(_OTHER_CODES)),
    status=st.sampled_from(list(PipelineStatus)),
)
def test_only_the_exact_retryable_outcome_is_eligible(
    retryable: set[str], others: set[str], status: PipelineStatus
) -> None:
    # Fail-closed allowlist invariant: any other status or extra reason stops the rounds.
    eligible = _eligible()
    candidate = eligible.first.model_copy(
        update={"status": status, "reason_codes": tuple(sorted(retryable | others))}
    )
    scope = round_scope(candidate, eligible.binding, eligible.support, 2)
    expected = (
        status is PipelineStatus.NOT_COMPLETED
        and retryable == set(RETRYABLE_REASON_CODES)
        and not others
    )
    assert (scope is not None) == expected
    if scope is not None:
        assert scope.edit_ids == ("ed2",) and scope.reference_ids == ("ref2",)


@pytest.mark.parametrize(
    "update",
    [
        {"multipass": (object(),)},
        # ``final_candidate`` is derived from the composite or the editor result.
        {"composite": None, "editor_result": None},
        {"technical_report": None},
        {"sent_resize": object()},
    ],
)
def test_a_retryable_outcome_without_an_exact_single_pass_scope_is_not_re_edited(
    update: dict[str, object],
) -> None:
    # A multipass result (its passes own their rounds), a missing candidate or report, or a
    # resized send has no exact round scope, so no round runs.
    eligible = _eligible()
    assert round_scope(eligible.first, eligible.binding, eligible.support, 2) is not None
    candidate = eligible.first.model_copy(update=update)
    assert round_scope(candidate, eligible.binding, eligible.support, 2) is None


class LosePresentKindDouble(EditorDouble):
    """Labelled editor double whose second call also undoes the ``ed1`` kind already present."""

    def __call__(self, request: Any, instruction: Any) -> Any:
        result = super().__call__(request, instruction)
        if len(self.requests) != 2 or result.candidate is None:
            return result
        with Image.open(io.BytesIO(result.candidate.data)) as candidate:
            pixels = candidate.convert("RGB")
        pixels.paste((0, 0, 0), (0, 0, 3, 3))
        out = io.BytesIO()
        pixels.save(out, format="PNG")
        data = out.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        assert result.provenance is not None
        return result.model_copy(
            update={
                "candidate": result.candidate.model_copy(
                    update={
                        "descriptor": result.candidate.descriptor.model_copy(
                            update={"sha256": digest, "byte_count": len(data)}
                        ),
                        "data": data,
                    }
                ),
                "provenance": result.provenance.model_copy(
                    update={"raw_candidate_sha256": digest, "raw_candidate_byte_count": len(data)}
                ),
            }
        )


def _sequential(
    monkeypatch: Any,
    *,
    editor: Any,
    rounds: int,
    composite: bool = True,
    mode: str = "sequential",
    visual: Any = None,
) -> Any:
    if mode == "overflow":
        # RR2: a reference-overflow multipass (route cap 1, two references) gets the
        # same rounds as a sequential object pass.
        return execute(
            monkeypatch, editor=editor, visual=visual, composite=composite, edit_rounds=rounds
        )
    return execute(
        monkeypatch,
        editor=editor,
        visual=visual,
        composite=composite,
        support_override=_two_reference_route(),
        automatic_add=_automatic_add("sequential"),
        edit_rounds=rounds,
    )


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("composite", [True, False])
def test_sequential_missing_kind_is_re_edited_alone_keeping_present_kinds(
    monkeypatch: Any, composite: bool, mode: str
) -> None:
    # F4: pass 2 (ed2) misses its kind once; the same editor re-edits only ed2 from that
    # pass's candidate, and the ed1 kind placed by pass 1 stays.
    result, editor, visual, _, sources = _sequential(
        monkeypatch, editor=MissingEditDouble(misses=2), rounds=2, composite=composite, mode=mode
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == len(result.multipass) == 3
    failed, retry = result.multipass[1], result.multipass[2]
    assert failed.status is PipelineStatus.NOT_COMPLETED
    assert set(failed.reason_codes) == RETRYABLE_REASON_CODES
    assert [item.reference_pass.object_id for item in result.multipass] == [
        result.multipass[0].reference_pass.object_id,
        failed.reference_pass.object_id,
        failed.reference_pass.object_id,
    ]
    assert [item.edit_id for item in editor.requests[2].edits] == ["ed2"]
    assert [item.reference_id for item in editor.requests[2].references] == ["ref2"]
    assert editor.requests[2].source.descriptor.sha256 == failed.final_candidate.descriptor.sha256
    assert sources[2] == failed.final_candidate.descriptor.sha256
    assert all(item.technical_report.source_sha256 == SOURCE_SHA for item in result.multipass)
    assert result.multipass_whole_verified and len(result.multipass_final_verifications) == 3
    assert retry.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    with Image.open(io.BytesIO(result.final_candidate.data)) as final:
        rgb = final.convert("RGB")
        assert rgb.getpixel((1, 1))[0] == 200 and rgb.getpixel((6, 6))[1] == 200
    assert [suffix for _, suffix in visual.calls] == ["pass-1", "pass-2", "pass-3", "whole-3"]


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize(("rounds", "editor_calls"), [(1, 2), (2, 3), (3, 4)])
def test_sequential_rounds_stop_at_the_configured_maximum(
    monkeypatch: Any, rounds: int, editor_calls: int, mode: str
) -> None:
    result, editor, *_ = _sequential(
        monkeypatch, editor=MissingEditDouble(misses=10), rounds=rounds, mode=mode
    )
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert len(editor.requests) == len(result.multipass) == editor_calls
    assert ("edit_rounds_exhausted" in result.reason_codes) == (rounds > 1)
    assert ROUND_SCOPE_UNSUPPORTED not in result.reason_codes
    assert not result.multipass_whole_verified


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("rounds", [1, 3])
def test_sequential_pass_that_loses_a_present_kind_is_not_re_edited(
    monkeypatch: Any, mode: str, rounds: int
) -> None:
    # The violated ed1 requirement is owned by an earlier pass, not this pass's edits,
    # so the fail-closed allowlist stops instead of re-editing, and names the skip
    # whenever rounds are configured (RR2).
    result, editor, *_ = _sequential(
        monkeypatch, editor=LosePresentKindDouble(), rounds=rounds, composite=False, mode=mode
    )
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert len(editor.requests) == 2
    assert "edit_rounds_exhausted" not in result.reason_codes
    assert (ROUND_SCOPE_UNSUPPORTED in result.reason_codes) == (rounds > 1)


def _off_from_call(monkeypatch: Any, calls: int) -> None:
    """Labelled double: after ``calls`` composed edits, the request's restore choice reads Off.

    It stands for a whole-picture edit whose repair is narrowed to a local, composited edit.
    """

    composed: list[str] = []
    original = ReviewedCorrectionComposer.compose

    def compose(self: Any, *args: Any, **kwargs: Any) -> Any:
        binding = original(self, *args, **kwargs)
        composed.append(binding.work.job_id)
        if len(composed) <= calls:
            return binding
        work = binding.work.model_copy(update={"keep_unchanged_requested": False})
        return replace(binding, work=work)

    monkeypatch.setattr(ReviewedCorrectionComposer, "compose", compose)


def test_a_repair_that_cannot_honour_off_keeps_the_earlier_picture_and_says_so(
    monkeypatch: Any,
) -> None:
    _off_from_call(monkeypatch, 1)
    run_ = run(monkeypatch)
    assert len(run_.editor.requests) == 1
    assert run_.result.final_candidate == run_.first.final_candidate
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert set(run_.result.reason_codes) == {
        *RETRYABLE_REASON_CODES,
        "edit_round_keep_unchanged_off_refused",
    }


@pytest.mark.parametrize("mode", _MODES)
def test_a_pass_repair_that_cannot_honour_off_keeps_the_earlier_picture_and_says_so(
    monkeypatch: Any, mode: str
) -> None:
    _off_from_call(monkeypatch, 2)
    result, editor, *_ = _sequential(
        monkeypatch, editor=MissingEditDouble(misses=2), rounds=2, mode=mode
    )
    assert len(editor.requests) == len(result.multipass) == 2
    assert result.status is PipelineStatus.NOT_COMPLETED
    assert "edit_round_keep_unchanged_off_refused" in result.reason_codes
    assert result.final_candidate == result.multipass[-1].final_candidate


@pytest.mark.parametrize(("composite", "calls"), [(True, 0), (False, 2)])
def test_a_pass_chain_with_a_composited_pass_refuses_off_before_its_first_editor_call(
    monkeypatch: Any, composite: bool, calls: int
) -> None:
    base = support_request()
    policy = base.policy.model_copy(update={"keep_unchanged": False})
    support = replace(
        base, policy=policy, evidence=replace(base.evidence, policy_sha256=policy_sha256(policy))
    )
    result, editor, *_ = execute(monkeypatch, composite=composite, support_override=support)
    assert len(editor.requests) == calls
    refused = result.reason_codes == ("keep_unchanged_off_refused_by_composite",)
    assert refused is composite
    assert (result.status is PipelineStatus.UNSUPPORTED) is composite


def test_a_pass_is_local_only_without_a_whole_picture_edit() -> None:
    plan = support_request().reviewed_plan.plan
    whole = plan.regions[0].model_copy(update={"kind": RegionKind.GLOBAL})
    mixed = plan.model_copy(update={"regions": (whole, *plan.regions[1:])})
    first, second = (edit.id for edit in plan.edits)
    assert _is_local_pass(plan, (first, second))
    assert _is_local_pass(mixed, (second,))
    assert not _is_local_pass(mixed, (first,))
    assert not _is_local_pass(mixed, (first, second))


def test_multipass_validator_requires_a_same_scope_re_edit_after_a_failed_pass(
    monkeypatch: Any,
) -> None:
    result, *_ = _sequential(monkeypatch, editor=MissingEditDouble(misses=2), rounds=2)
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    first, failed, retry = result.multipass
    relabelled = failed.model_copy(
        update={"reference_pass": replace(failed.reference_pass, object_id="other")}
    )
    with pytest.raises(ValueError, match="without every pass and whole verification"):
        CorrectionPipelineResult(**(fields | {"multipass": (first, relabelled, retry)}))
    terminal_failed = retry.model_copy(update={"status": PipelineStatus.NOT_COMPLETED})
    with pytest.raises(ValueError, match="without every pass and whole verification"):
        CorrectionPipelineResult(**(fields | {"multipass": (first, failed, terminal_failed)}))


def test_unowned_violated_mandatory_requirement_is_not_re_edited() -> None:
    # M2: a violated mandatory requirement that no plan edit owns has no exact scope.
    eligible = _eligible()
    plan = eligible.support.reviewed_plan.plan
    unowned = plan.model_copy(
        update={
            "edits": tuple(
                edit.model_copy(
                    update={
                        "requirement_ids": tuple(
                            value for value in edit.requirement_ids if value != "q2"
                        )
                    }
                )
                for edit in plan.edits
            )
        }
    )
    support = replace(
        eligible.support,
        reviewed_plan=eligible.support.reviewed_plan.model_copy(update={"plan": unowned}),
    )
    assert round_scope(eligible.first, eligible.binding, support, 2) is None


def _unowned_support() -> Any:
    eligible = _eligible()
    plan = eligible.support.reviewed_plan.plan
    edits = tuple(
        edit.model_copy(
            update={"requirement_ids": tuple(v for v in edit.requirement_ids if v != "q2")}
        )
        for edit in plan.edits
    )
    return replace(
        eligible.support,
        reviewed_plan=eligible.support.reviewed_plan.model_copy(
            update={"plan": plan.model_copy(update={"edits": edits})}
        ),
    )


@pytest.mark.parametrize(
    ("update", "unowned", "within", "expected"),
    [
        ({}, False, None, None),
        ({}, False, ("ed2",), None),
        ({}, False, ("ed1",), ROUND_SCOPE_UNSUPPORTED),
        ({}, True, None, ROUND_SCOPE_UNSUPPORTED),
        ({"sent_resize": object()}, False, None, ROUNDS_NOT_APPLICABLE_RESIZED),
        ({"status": PipelineStatus.NEEDS_REVIEW}, False, None, None),
        ({"reason_codes": ("mandatory_preservation_failed",)}, False, None, None),
    ],
)
def test_round_skip_reason_names_every_skip_of_a_retry_shaped_result(
    update: dict[str, object], unowned: bool, within: tuple[str, ...] | None, expected: Any
) -> None:
    # RR2 class invariant: a retry-shaped result either has an exact scope or a named skip;
    # a result that is not retry-shaped keeps only its own reasons.
    eligible = _eligible()
    support = _unowned_support() if unowned else eligible.support
    candidate = eligible.first.model_copy(update=update)
    assert round_skip_reason(candidate, eligible.binding, support, within=within) == expected


def _rounds_without_editor(first: Any, support: Any, rounds: int) -> Any:
    eligible = _eligible()

    def unreachable(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a skipped round must not reach the editor")

    composer: Any = SimpleNamespace(compose=unreachable)
    registry: Any = SimpleNamespace(resolve_placement=unreachable)
    resolved: Any = SimpleNamespace(
        settings=SimpleNamespace(execution=SimpleNamespace(max_edit_rounds=rounds))
    )
    return run_edit_rounds(
        first=first,
        first_binding=eligible.binding,
        auto_references=None,
        composer=composer,
        registry=registry,
        authorization=SimpleNamespace(job_id="job", actor_id="actor"),
        resolved=resolved,
        support=support,
        deadline_monotonic=time.monotonic() + 30.0,
        cancelled=lambda: False,
        select_transport_source=unreachable,
    )


@pytest.mark.parametrize("rounds", [1, 2])
@pytest.mark.parametrize(
    ("update", "unowned", "expected"),
    [
        ({"sent_resize": object()}, False, ROUNDS_NOT_APPLICABLE_RESIZED),
        ({}, True, ROUND_SCOPE_UNSUPPORTED),
    ],
)
def test_a_first_result_without_a_round_names_the_skip(
    update: dict[str, object], unowned: bool, expected: str, rounds: int
) -> None:
    # RR2: the single-pass entry no longer returns a retry-shaped result silently; with
    # rounds off by configuration (1) nothing is skipped, so nothing is named.
    eligible = _eligible()
    support = _unowned_support() if unowned else eligible.support
    result = _rounds_without_editor(eligible.first.model_copy(update=update), support, rounds)
    assert (expected in result.reason_codes) == (rounds > 1)
    assert set(result.reason_codes) - {expected} == RETRYABLE_REASON_CODES
    assert not result.edit_rounds


@pytest.mark.parametrize("deployment", [2, 3])
def test_a_round_whose_scope_turns_inexact_names_the_skip(
    monkeypatch: Any, deployment: int
) -> None:
    # RR2 in-loop and after-loop exits: a labelled round_scope double makes every round
    # result's scope inexact (as an unowned violation would), so no further round runs.
    real = edit_rounds.round_scope

    def first_only(result: Any, *args: Any) -> Any:
        return None if result.reference_pass is not None else real(result, *args)

    monkeypatch.setattr(edit_rounds, "round_scope", first_only)
    run_ = run(monkeypatch, deployment_rounds=deployment, editor=MissingEditDouble(misses=10))
    assert len(run_.editor.requests) == len(run_.result.edit_rounds) == 2
    assert run_.result.status is PipelineStatus.NOT_COMPLETED
    assert ROUND_SCOPE_UNSUPPORTED in run_.result.reason_codes
    assert "edit_rounds_exhausted" not in run_.result.reason_codes
