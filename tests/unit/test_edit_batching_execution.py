"""R3-EDIT-BATCHING (decision 301d, R-252): chained batched passes through the real pipeline.

Real assembly, pipeline, compositor and technical verifier; the admission, editor, VLM and
artifact store are the labelled doubles of ``test_reference_pass_execution``. CPU only.
"""

from __future__ import annotations

import io
import json
import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

import image_correction.reference_pass_execution as pass_execution
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    RequirementStatus,
)
from image_correction.config import CorrectionEditBatchingSettings
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.edit_batching import (
    EditGroup,
    coupling_groups,
    narrow_pass,
    partition_digest,
    partition_passes,
)
from image_correction.edit_rounds import (
    RETRYABLE_REASON_CODES,
    ROUND_SCOPE_UNSUPPORTED,
    round_scope,
    round_skip_reason,
)
from image_correction.editor_contracts import MaskTransport, ReferenceSupport
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.observation_audit import assemble_audit_plan
from image_correction.support_assembly import ReferenceImageEvidence, effective_reference_ids
from image_correction.user_supplied_references import USER_REFERENCES_OVER_REFERENCE_LIMIT
from tests.support.frozen_clock import freeze_monotonic
from tests.unit.test_count_removal_support import mixed_count_request
from tests.unit.test_edit_batching import examples
from tests.unit.test_editor_placed_plan import validate as validate_editor_placed
from tests.unit.test_editor_placed_support import support_request as editor_placed_request
from tests.unit.test_missing_object_placement import (
    ABSENT,
    MISSING,
    SAT,
    add,
    cat_ledger,
    verdicts,
)
from tests.unit.test_reference_pass_execution import (
    EditorDouble,
    VisualDouble,
    _two_reference_route,
    _with_user_references,
    execute,
    pass_reports,
    support_request,
)
from tests.unit.test_support_assembly import PROMPT, SOURCE, SOURCE_SHA, _mask, _png

# Test fixture geometry on the 8 x 8 source: each edit owns one placement box.
BOXES = {"ed1": (0, 0, 3, 3), "ed2": (5, 5, 8, 8), "ed3": (0, 5, 3, 8)}
COLOURS = {"ed1": (200, 20, 30), "ed2": (10, 200, 30), "ed3": (30, 30, 200)}
# Drift colour keeps every requirement pixel's checked channel at 200.
DRIFT = (200, 200, 200)


def batching(
    mode: str = "batched",
    maximum: int = 1,
    *,
    route: str = "route",
) -> CorrectionEditBatchingSettings:
    return CorrectionEditBatchingSettings.model_validate(
        {
            "mode": mode,
            "max_edits_per_request_by_route": {route: maximum},
            "pass_timeout_seconds": 1.0,
        }
    )


def independent_request(*, objects: int = 2, references: int = 1) -> Any:
    """``support_request`` with every ADD on its own entity, so no two edits couple."""

    support = support_request()
    payload = support.reviewed_plan.plan.model_dump(mode="json")
    payload["entities"].append({**payload["entities"][0], "id": "e2", "description": "A bowl."})
    payload["regions"][1]["target_entity_ids"] = ["e2"]
    payload["edits"][1]["target_entity_ids"] = ["e2"]
    bindings = list(support.evidence.reference_bindings)
    images = dict(support.evidence.reference_images)
    if objects == 3:
        payload["requirements"].append({**payload["requirements"][1], "id": "q3", "text": "A jug."})
        payload["entities"].append({**payload["entities"][1], "id": "e3", "description": "A jug."})
        payload["regions"].append(
            {
                **payload["regions"][1],
                "id": "r-third",
                "target_entity_ids": ["e3"],
                "box_xyxy_norm": [0.0, 0.625, 0.375, 1.0],
            }
        )
        payload["edits"].append(
            {
                **payload["edits"][1],
                "id": "ed3",
                "requirement_ids": ["q3"],
                "target_entity_ids": ["e3"],
                "region_ids": ["r-third"],
                "reference_ids": ["ref3"],
                "change_instruction": "Add the jug.",
            }
        )
        bindings.append(
            bindings[1].model_copy(
                update={
                    "binding_id": "binding-3",
                    "requirement_id": "q3",
                    "reference_asset_id": "ref3",
                    "reference_version_id": "ref-version-3",
                }
            )
        )
        images["ref3"] = ReferenceImageEvidence("ref3", "reference-image-3", _png((80, 90, 100)))
    refs = {f"ref{index}": frozenset({f"q{index}"}) for index in range(1, objects + 1)}
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=support.policy,
            reference_ids=frozenset(refs),
            reference_requirement_allowlist=refs,
        ),
    )
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=support.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(plan)}
        ),
    )
    evidence = replace(
        support.evidence,
        plan_sha256=replay.provenance.plan_sha256,
        approved_placement_region_ids=frozenset(region["id"] for region in payload["regions"]),
        reference_bindings=tuple(bindings),
        reference_images=images,
    )
    capabilities = support.capabilities.model_copy(
        update={
            "max_reference_images": references,
            "reference_support": ReferenceSupport.SINGLE
            if references == 1
            else ReferenceSupport.MULTIPLE,
        }
    )
    return replace(support, reviewed_plan=replay, evidence=evidence, capabilities=capabilities)


class BoxEditor(EditorDouble):
    """Labelled editor double: paints every requested edit's box; may skip or drift."""

    def __init__(
        self,
        *,
        skip_first: frozenset[str] = frozenset(),
        drift_at: tuple[int, tuple[int, int]] | None = None,
        repaint: dict[int, str] | None = None,
        first_call_delay_seconds: float = 0.0,
    ) -> None:
        super().__init__()
        self.skip_first, self.drift_at, self.repaint = skip_first, drift_at, repaint or {}
        self.first_call_delay_seconds = first_call_delay_seconds

    def paint(self, pixels: Any, request: Any) -> None:
        call = len(self.requests)
        if call == 1 and self.first_call_delay_seconds:
            # Simulated slow runner: real time passes while the frozen clock stands still.
            time.sleep(self.first_call_delay_seconds)
        for edit in request.edits:
            if call == 1 and edit.edit_id in self.skip_first:
                continue
            pixels.paste(COLOURS[edit.edit_id], BOXES[edit.edit_id])
        if call in self.repaint:
            # A redraw of another edit's box (a kept object changed by this request).
            pixels.paste((90, 90, 90), BOXES[self.repaint[call]])
        if self.drift_at is not None and self.drift_at[0] == call:
            pixels.putpixel(self.drift_at[1], DRIFT)


class BoxVisual(VisualDouble):
    PIXELS: ClassVar[dict[str, tuple[tuple[int, int], int]]] = {
        "q1": ((1, 1), 0),
        "q2": ((6, 6), 1),
        "q3": ((1, 6), 2),
    }


def pixels_of(data: bytes) -> list[Any]:
    with Image.open(io.BytesIO(data)) as image:
        return list(image.convert("RGB").get_flattened_data())


def inside(point: tuple[int, int], box: tuple[int, int, int, int]) -> bool:
    return box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3]


def reports(editor: Any) -> list[dict[str, Any]]:
    return [
        json.loads(row[3])
        for row in editor.artifact_store.records
        if row[1].value == "final_report" and b"multipass-pass-v1" in row[3]
    ]


def expected_digest(support: Any, settings_: CorrectionEditBatchingSettings) -> str:
    plan = support.reviewed_plan.plan
    cap = support.policy.reference_budget(support.capabilities.max_reference_images)
    maximum = settings_.max_edits_for("route")
    groups = coupling_groups(
        plan,
        references_by_edit={edit.id: edit.reference_ids for edit in plan.edits},
        mandatory_reference_ids=frozenset(
            value for edit in plan.edits for value in edit.reference_ids
        ),
        reference_cap=cap,
        overflow_policy="refuse",
    )
    passes = partition_passes(
        groups,
        mode=settings_.mode,
        max_edits=maximum,
        reference_cap=cap,
    )
    return partition_digest(passes, mode=settings_.mode, max_edits=maximum, reference_cap=cap)


def test_a_chain_edits_each_pass_in_its_own_support_and_checks_the_whole_against_the_source(
    monkeypatch: Any,
) -> None:
    support, settings_ = independent_request(), batching(maximum=1)
    result, editor, visual, _, sources = execute(
        monkeypatch, support_override=support, edit_batching=settings_, visual=BoxVisual()
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    # One plan edit per request at maximum 1; pass 2 edits pass 1's candidate.
    assert [[item.edit_id for item in request.edits] for request in editor.requests] == [
        ["ed1"],
        ["ed2"],
    ]
    first = result.multipass[0].final_candidate.descriptor.sha256
    assert editor.requests[1].source.descriptor.sha256 == first
    assert sources[:2] == [SOURCE_SHA, first]
    assert [item.chained_support for item in result.multipass] == ["pass", "pass"]
    assert [item.technical_report.source_sha256 for item in result.multipass] == [
        SOURCE_SHA,
        first,
    ]
    # The whole check compares the final with the original source over both supports.
    assert result.chained_support == "whole" and result.multipass_whole_verified
    assert result.technical_report.source_sha256 == SOURCE_SHA
    assert all(item.chained_support == "whole" for item in result.multipass_final_verifications)
    assert [source for source, _ in visual.calls] == [SOURCE_SHA, first, SOURCE_SHA]
    # Each pass's composite support is its own box only, never a cumulative mask.
    for item, edit_id in zip(result.multipass, ("ed1", "ed2"), strict=True):
        mask = pixels_of(item.composite.support_mask_png)
        marked = {index for index, value in enumerate(mask) if value != (0, 0, 0)}
        box = BOXES[edit_id]
        assert marked == {
            y * 8 + x for x in range(box[0], box[2]) for y in range(box[1], box[3])
        }, edit_id
    documents = reports(editor)
    digest = expected_digest(support, settings_)
    assert documents and {item["edit_batch_partition_sha256"] for item in documents} == {digest}
    # Validator: a chained pass whose technical source is not the previous candidate fails.
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    second = result.multipass[1]
    unchained = second.model_copy(
        update={
            "technical_report": second.technical_report.model_copy(
                update={"source_sha256": SOURCE_SHA}
            )
        }
    )
    with pytest.raises(ValueError):
        CorrectionPipelineResult(**(fields | {"multipass": (result.multipass[0], unchained)}))
    with pytest.raises(ValueError):
        CorrectionPipelineResult(**(fields | {"chained_support": None}))
    mixed = (result.multipass[0], second.model_copy(update={"chained_support": None}))
    with pytest.raises(ValueError):
        CorrectionPipelineResult(**(fields | {"multipass": mixed}))


def test_the_same_plan_replays_the_same_partition_digest(monkeypatch: Any) -> None:
    support, settings_ = independent_request(), batching(maximum=1)
    digests = []
    for _ in range(2):
        _, editor, *_ = execute(
            monkeypatch, support_override=support, edit_batching=settings_, visual=BoxVisual()
        )
        digests.append({item["edit_batch_partition_sha256"] for item in reports(editor)})
    assert digests[0] == digests[1] and len(digests[0]) == 1


def test_fitting_edits_keep_one_editor_request(monkeypatch: Any) -> None:
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(references=2),
        edit_batching=batching(maximum=5),
        allow_single=True,
    )
    assert result is None and not editor.requests


def test_sequential_mode_runs_one_pass_per_coupled_group(monkeypatch: Any) -> None:
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(references=2),
        edit_batching=batching("sequential", maximum=5),
        visual=BoxVisual(),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert [len(request.edits) for request in editor.requests] == [1, 1]
    assert result.chained_support == "whole"


@pytest.mark.parametrize(
    ("support", "settings_", "code"),
    [
        (independent_request, batching("one_pass", maximum=1), "edit_batch_size_exceeded"),
        (independent_request, batching(route="other"), "edit_batch_route_unconfigured"),
        # Both fixture edits target entity e1, so they couple and cannot split: with one
        # reference slot their two mandatory references cannot share a request either.
        (support_request, batching(maximum=1), "edit_batch_reference_limit_exceeded"),
        (_two_reference_route, batching(maximum=1), "coupled_group_exceeds_editor_capacity"),
    ],
)
def test_refusals_are_named_and_reach_no_editor(
    monkeypatch: Any, support: Any, settings_: Any, code: str
) -> None:
    result, editor, *_ = execute(monkeypatch, support_override=support(), edit_batching=settings_)
    assert result.status is PipelineStatus.UNSUPPORTED and result.reason_codes == (code,)
    assert not editor.requests


def deadline_reports(editor: Any) -> list[dict[str, Any]]:
    return [
        json.loads(row[3])
        for row in editor.artifact_store.records
        if row[1].value == "final_report" and b"edit-batch-deadline-v1" in row[3]
    ]


def test_a_chain_its_deadline_cannot_hold_is_refused_with_its_seconds(monkeypatch: Any) -> None:
    # R-248: no pass cap; three passes need 3 x (pass + whole window) x 1 s = 6 s.
    support, settings_ = independent_request(objects=3), batching(maximum=1)
    result, editor, *_ = execute_frozen(
        monkeypatch, support_override=support, edit_batching=settings_, deadline_seconds=5.5
    )
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("edit_batch_deadline_exceeded",)
    assert not editor.requests and not reports(editor)
    (document,) = deadline_reports(editor)
    assert document.pop("available_seconds") == 5.5
    assert document == {
        "schema_version": "edit-batch-deadline-v1",
        "reason_code": "edit_batch_deadline_exceeded",
        "edit_batch_partition_sha256": expected_digest(support, settings_),
        "passes": 3,
        "pass_timeout_seconds": 1.0,
        "needed_seconds": 6.0,
    }
    # The same chain runs when its deadline holds it.
    result, editor, *_ = execute_frozen(
        monkeypatch,
        support_override=support,
        edit_batching=settings_,
        editor=BoxEditor(),
        visual=BoxVisual(),
        deadline_seconds=6.5,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 3 and not deadline_reports(editor)


# Test-only whole-second origin: every frozen deadline is exact in floating point.
FROZEN_NOW = 1024.0


def execute_frozen(monkeypatch: Any, **kwargs: Any) -> Any:
    """Run `execute` with one frozen clock for every deadline reader on the chain path.

    The pass runner derives each pass window from its own reading and hands the deadline to
    the pipeline, support assembly and auto-reference steps, which hold their own clock
    parameters. All of them must read the same frozen value or an exact-deadline outcome
    depends on speed.
    """

    freeze_monotonic(monkeypatch, FROZEN_NOW, pass_execution, sys.modules[execute.__module__])
    return execute(monkeypatch, **kwargs)


def test_a_chain_its_deadline_holds_exactly_runs(monkeypatch: Any) -> None:
    # The refusal is strict: needed == available runs. One frozen clock serves the whole
    # path, so the 6 s are exact in floating point and independent of runner speed.
    result, editor, *_ = execute_frozen(
        monkeypatch,
        support_override=independent_request(objects=3),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(),
        visual=BoxVisual(),
        deadline_seconds=6.0,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 3 and not deadline_reports(editor)


def test_an_exact_deadline_chain_does_not_depend_on_runner_speed(monkeypatch: Any) -> None:
    # A first editor call that really takes longer than a pass window leaves the frozen
    # clock still: any deadline reader left on the real clock would now read a spent window.
    result, editor, *_ = execute_frozen(
        monkeypatch,
        support_override=independent_request(objects=3),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(first_call_delay_seconds=1.1),
        visual=BoxVisual(),
        deadline_seconds=6.0,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 3 and not deadline_reports(editor)


def test_a_chain_one_second_short_is_refused_with_a_frozen_clock(monkeypatch: Any) -> None:
    result, editor, *_ = execute_frozen(
        monkeypatch,
        support_override=independent_request(objects=3),
        edit_batching=batching(maximum=1),
        deadline_seconds=5.0,
    )
    assert result.reason_codes == ("edit_batch_deadline_exceeded",)
    assert not editor.requests
    (document,) = deadline_reports(editor)
    assert document["available_seconds"] == 5.0 and document["needed_seconds"] == 6.0


def test_an_editor_placed_plan_is_never_batched(monkeypatch: Any) -> None:
    payload = assemble_audit_plan(
        ledger=cat_ledger(),
        verdicts=verdicts(MISSING, SAT, MISSING, ABSENT),
        proposals={0: add("bench"), 2: add("cat")},
        editor_placed=True,
    )
    plan = validate_editor_placed(payload)
    assert len(plan.edits) == 2
    support = editor_placed_request(MaskTransport.NONE)
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=support.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(plan)}
        ),
    )
    support = replace(
        support,
        reviewed_plan=replay,
        evidence=replace(
            support.evidence,
            plan_sha256=replay.provenance.plan_sha256,
            approved_placement_region_ids=frozenset(region.id for region in plan.regions),
        ),
    )
    result, editor, *_ = execute(
        monkeypatch, support_override=support, edit_batching=batching(maximum=1)
    )
    assert result.reason_codes == ("editor_placed_batching_unsupported",)
    assert not editor.requests


def test_a_native_pass_redrawing_an_earlier_support_fails_its_own_check(monkeypatch: Any) -> None:
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(repaint={2: "ed1"}),
        visual=BoxVisual(),
        composite=False,
    )
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(editor.requests) == 2 and not result.multipass_whole_verified
    assert "technical_candidate_rejected" in result.reason_codes


def test_a_composite_pass_keeps_the_previous_candidate_outside_its_own_support(
    monkeypatch: Any,
) -> None:
    result, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(repaint={2: "ed1"}),
        visual=BoxVisual(),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    # The raw candidate keeps the redraw; the composite keeps pass 1's object.
    raw = pixels_of(result.multipass[1].editor_result.candidate.data)
    final = pixels_of(result.final_candidate.data)
    assert raw[1 * 8 + 1] == (90, 90, 90) and final[1 * 8 + 1] == COLOURS["ed1"]


@settings(max_examples=examples(24), deadline=None)
@given(
    x=st.integers(0, 7),
    y=st.integers(0, 7),
    drifting_pass=st.sampled_from((1, 2)),
    composite=st.booleans(),
)
def test_no_pass_changes_a_pixel_outside_its_own_support(
    x: int, y: int, drifting_pass: int, composite: bool
) -> None:
    point, own = (x, y), BOXES[("ed1", "ed2")[drifting_pass - 1]]
    with pytest.MonkeyPatch.context() as patch:
        result, *_ = execute(
            patch,
            support_override=independent_request(),
            edit_batching=batching(maximum=1),
            editor=BoxEditor(drift_at=(drifting_pass, point)),
            visual=BoxVisual(),
            composite=composite,
        )
    passed = result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    if not composite:
        # A native pass is accepted only when its change stays inside its own support.
        assert passed is inside(point, own), result.reason_codes
    else:
        assert passed, result.reason_codes
    if not passed:
        return
    clean = pixels_of(SOURCE)
    for edit_id, box in BOXES.items():
        if edit_id != "ed3":
            for px in range(box[0], box[2]):
                for py in range(box[1], box[3]):
                    clean[py * 8 + px] = COLOURS[edit_id]
    final = pixels_of(result.final_candidate.data)
    changed = {index for index, (a, b) in enumerate(zip(clean, final, strict=True)) if a != b}
    assert changed <= {y * 8 + x} and (not changed or inside(point, own))


@pytest.mark.parametrize("drop", ["one", "all"])
def test_a_whole_union_missing_a_pass_support_fails_closed(monkeypatch: Any, drop: str) -> None:
    real = pass_execution.replace

    def tampered(target: Any, /, **changes: Any) -> Any:
        if changes.get("whole_support_masks"):
            masks = changes["whole_support_masks"]
            changes["whole_support_masks"] = masks[1:] if drop == "one" else ()
        return real(target, **changes)

    monkeypatch.setattr(pass_execution, "replace", tampered)
    result, _, visual, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        visual=BoxVisual(),
    )
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == (
        "multipass_whole_technical_failed",
        "multipass_partial_candidate",
    )
    assert not result.multipass_whole_verified and len(visual.calls) == 2


def test_a_raw_final_outside_the_tampered_union_never_passes(monkeypatch: Any) -> None:
    real = pass_execution.replace

    def tampered(target: Any, /, **changes: Any) -> Any:
        if changes.get("whole_support_masks"):
            changes["whole_support_masks"] = changes["whole_support_masks"][1:]
        return real(target, **changes)

    monkeypatch.setattr(pass_execution, "replace", tampered)
    result, _, visual, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        visual=BoxVisual(),
        composite=False,
    )
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert not result.multipass_whole_verified and len(visual.calls) == 2


def test_a_pass_without_a_support_mask_ends_in_review(monkeypatch: Any) -> None:
    real = ReviewedCorrectionComposer.compose

    def compose(self: Any, *args: Any, **kwargs: Any) -> Any:
        binding = real(self, *args, **kwargs)
        mask = binding.work.diagnostic_support_mask_png
        if kwargs.get("reference_pass") is None or mask is None:
            return binding
        runner = binding.runner
        # The pass still runs with its mask; only the carried-forward support is missing.
        return replace(
            binding,
            work=binding.work.model_copy(update={"diagnostic_support_mask_png": None}),
            runner=lambda work: runner(
                work.model_copy(update={"diagnostic_support_mask_png": mask})
            ),
        )

    monkeypatch.setattr(ReviewedCorrectionComposer, "compose", compose)
    result, editor, visual, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        visual=BoxVisual(),
        composite=False,
    )
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.reason_codes == (
        "multipass_whole_support_unavailable",
        "multipass_partial_candidate",
    )
    assert len(editor.requests) == 2 and len(visual.calls) == 2


def test_a_round_re_edits_only_the_failed_edit_of_its_pass(monkeypatch: Any) -> None:
    # Three independent edits at maximum 2: passes [ed1, ed2] then [ed3].
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(objects=3, references=2),
        edit_batching=batching(maximum=2),
        editor=BoxEditor(skip_first=frozenset({"ed2"})),
        visual=BoxVisual(),
        edit_rounds=2,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert [[item.edit_id for item in request.edits] for request in editor.requests] == [
        ["ed1", "ed2"],
        ["ed2"],
        ["ed3"],
    ]
    # The round edits the pass's own candidate, keeping ed1's object.
    first = result.multipass[0].final_candidate.descriptor.sha256
    assert editor.requests[1].source.descriptor.sha256 == first
    assert len(result.multipass) == 3 and result.chained_support == "whole"


def test_a_batched_chain_sends_the_user_references_first_in_every_pass(monkeypatch: Any) -> None:
    # Decision 506 (E1c C10): maximum 1 edit per request gives two passes, each holding the
    # user reference beside its own plan reference within the two-slot route.
    support = _with_user_references(1, route=independent_request(references=2))
    user_id = support.user_references[0].reference_id
    result, editor, visual, *_ = execute(
        monkeypatch,
        support_override=support,
        edit_batching=batching(maximum=1),
        visual=BoxVisual(),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert [[item.edit_id for item in request.edits] for request in editor.requests] == [
        ["ed1"],
        ["ed2"],
    ]
    assert [[item.reference_id for item in request.references] for request in editor.requests] == [
        [user_id, "ref1"],
        [user_id, "ref2"],
    ]
    assert result.chained_support == "whole" and result.multipass_whole_verified
    assert visual.whole_reference_ids == (user_id, "ref1", "ref2")
    documents = [item for item in pass_reports(editor) if item["phase"] in {"pass", "whole"}]
    assert documents and all(item["user_reference_ids"] == [user_id] for item in documents)
    # The partition digest is the plan's own: the user set is bound by the job's request digest.
    digests = {item["edit_batch_partition_sha256"] for item in documents}
    assert len(digests) == 1


def test_a_batched_round_re_edit_keeps_the_user_references(monkeypatch: Any) -> None:
    support = _with_user_references(1, route=independent_request(objects=3, references=3))
    user_id = support.user_references[0].reference_id
    result, editor, *_ = execute(
        monkeypatch,
        support_override=support,
        edit_batching=batching(maximum=2),
        editor=BoxEditor(skip_first=frozenset({"ed2"})),
        visual=BoxVisual(),
        edit_rounds=2,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert [[item.edit_id for item in request.edits] for request in editor.requests] == [
        ["ed1", "ed2"],
        ["ed2"],
        ["ed3"],
    ]
    # The narrowed round scope keeps the user reference first, then its own plan reference.
    assert [[item.reference_id for item in request.references] for request in editor.requests] == [
        [user_id, "ref1", "ref2"],
        [user_id, "ref2"],
        [user_id, "ref3"],
    ]


def test_a_batched_chain_whose_pass_cannot_hold_the_user_references_is_refused_labelled(
    monkeypatch: Any,
) -> None:
    # A one-slot route holds one user reference but no plan reference beside it.
    support = _with_user_references(1, route=independent_request(references=1))
    result, editor, *_ = execute(
        monkeypatch, support_override=support, edit_batching=batching(maximum=1)
    )
    assert result.status is PipelineStatus.UNSUPPORTED
    assert result.reason_codes == ("edit_batch_reference_limit_exceeded",)
    assert not editor.requests
    # Two user references exceed the one-slot route outright.
    two = _with_user_references(2, route=independent_request(references=1))
    result, editor, *_ = execute(
        monkeypatch, support_override=two, edit_batching=batching(maximum=1)
    )
    assert result.reason_codes == (USER_REFERENCES_OVER_REFERENCE_LIMIT,)
    assert not editor.requests


def test_a_kept_requirement_changed_inside_the_pass_support_stops_the_chain(
    monkeypatch: Any,
) -> None:
    """Must-keep: an edit that changes an earlier pass's object is caught by verification."""

    support = independent_request(objects=3, references=2)
    payload = support.reviewed_plan.plan.model_dump(mode="json")
    # ed3's support covers ed1's object, so the composite cannot undo a redraw there.
    payload["regions"][2]["box_xyxy_norm"] = [0.0, 0.0, 0.375, 1.0]
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            policy=support.policy,
            reference_ids=frozenset({"ref1", "ref2", "ref3"}),
            reference_requirement_allowlist={
                f"ref{index}": frozenset({f"q{index}"}) for index in (1, 2, 3)
            },
        ),
    )
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=support.reviewed_plan.provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(plan)}
        ),
    )
    support = replace(
        support,
        reviewed_plan=replay,
        evidence=replace(support.evidence, plan_sha256=replay.provenance.plan_sha256),
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=support,
        edit_batching=batching(maximum=2),
        editor=BoxEditor(repaint={2: "ed1"}),
        visual=BoxVisual(),
        edit_rounds=2,
    )
    # q1 (owned by pass 1) is violated in pass 2: no round may re-edit another pass's edit.
    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert len(editor.requests) == 2 and not result.multipass_whole_verified


def test_the_chain_refuses_without_deadline_budget_and_stops_on_cancellation(
    monkeypatch: Any,
) -> None:
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        deadline_seconds=0.5,
    )
    # The chain-level check runs before the per-pass window gate.
    assert result.reason_codes == ("edit_batch_deadline_exceeded",)
    assert not editor.requests
    result, editor, *_ = execute(
        monkeypatch,
        support_override=independent_request(),
        edit_batching=batching(maximum=1),
        visual=BoxVisual(),
        cancel_at_second=True,
    )
    assert result.status is PipelineStatus.CANCELLED and len(editor.requests) == 1
    assert not result.multipass_whole_verified


def test_without_a_batching_block_the_legacy_chain_is_unchanged(monkeypatch: Any) -> None:
    """The reference-overflow chain keeps its cumulative support and carries no digest."""

    result, editor, *_ = execute(monkeypatch)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert result.chained_support is None
    assert all(item.chained_support is None for item in result.multipass)
    documents = reports(editor)
    assert documents and all("edit_batch_partition_sha256" not in item for item in documents)


def _mixed_count() -> tuple[Any, Any, tuple[EditGroup, ...]]:
    """Decision 302b fixture: a counted removal beside an overlapping attribute edit."""

    # The attribute region covers a kept instance (column 0) and the removed one (column 1).
    support, _ = mixed_count_request(_mask((0, 0, 2, 4)))
    plan = support.reviewed_plan.plan
    groups = coupling_groups(
        plan,
        references_by_edit=effective_reference_ids(support),
        mandatory_reference_ids=frozenset(),
        reference_cap=0,
        overflow_policy="refuse",
    )
    return support, plan, groups


def _round_inputs(plan: Any, violated: set[str]) -> tuple[Any, Any]:
    """Labelled doubles carrying only the result and binding fields ``round_scope`` reads."""

    checks = tuple(
        SimpleNamespace(
            requirement_id=item.id,
            status=RequirementStatus.VIOLATED
            if item.id in violated
            else RequirementStatus.SATISFIED,
        )
        for item in plan.requirements
    )
    result = SimpleNamespace(
        status=PipelineStatus.NOT_COMPLETED,
        reason_codes=tuple(sorted(RETRYABLE_REASON_CODES)),
        final_candidate=object(),
        technical_report=object(),
        multipass=(),
        sent_resize=None,
        visual_report=SimpleNamespace(payload=SimpleNamespace(checks=checks)),
    )
    binding = SimpleNamespace(
        work=SimpleNamespace(
            requirements=tuple(
                SimpleNamespace(requirement_id=item.id, mandatory=True, applicable=True)
                for item in plan.requirements
            ),
            dropped_edit_ids=(),
        )
    )
    return result, binding


def test_a_counted_removal_shares_a_pass_with_an_overlapping_edit() -> None:
    _, plan, groups = _mixed_count()
    removal, other = plan.edits
    assert (removal.operation.value, other.operation.value) == ("remove", "attribute")
    # No overlap guard and no isolation by kind: two groups that fit one request together.
    assert [group.edit_ids for group in groups] == [(removal.id,), (other.id,)]
    (shared,) = partition_passes(groups, mode="batched", max_edits=5, reference_cap=0)
    assert shared.edit_ids == (removal.id, other.id)
    # Over the maximum the removal is one plan edit like any other, ranked first.
    first, second = partition_passes(groups, mode="batched", max_edits=1, reference_cap=0)
    assert (first.edit_ids, second.edit_ids) == ((removal.id,), (other.id,))


def test_a_failed_removal_is_the_only_edit_its_round_re_edits() -> None:
    support, plan, groups = _mixed_count()
    removal, other = plan.edits
    (shared,) = partition_passes(groups, mode="batched", max_edits=5, reference_cap=0)
    for failing in (removal, other):
        result, binding = _round_inputs(plan, set(failing.requirement_ids))
        owners = round_scope(result, binding, support, 2)
        assert owners is not None and owners.edit_ids == (failing.id,)
        assert narrow_pass(shared, groups, owners.edit_ids).edit_ids == (failing.id,)
        assert round_skip_reason(result, binding, support, within=shared.edit_ids) is None


@pytest.mark.parametrize("with_removal", [False, True])
def test_a_kept_instance_changed_by_another_edit_gets_no_round(with_removal: bool) -> None:
    support, plan, _ = _mixed_count()
    owned = {value for edit in plan.edits for value in edit.requirement_ids}
    (kept,) = [item.id for item in plan.requirements if item.id not in owned]
    violated = {kept, *(plan.edits[0].requirement_ids if with_removal else ())}
    result, binding = _round_inputs(plan, violated)
    # Must-keep: no edit owns the kept instance, so nothing is re-edited and the chain stops.
    assert round_scope(result, binding, support, 2) is None
    assert round_skip_reason(result, binding, support) == ROUND_SCOPE_UNSUPPORTED
