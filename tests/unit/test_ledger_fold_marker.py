"""T-LEDGER-FOLD attempt 2 (decision 561): the event flag, the edit-job marker, the repair hold.

The planner sets ``requested_edit`` on an event item that is the edit order itself; the typed
``edit_job`` field of the request marks an Images Edit job; the fold needs both. Shapes on the
English prompt are labelled generated stand-ins (SIMULATED V22 flags), never live planner output.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import CorrectionRequest
from image_correction.merged_vlm_repair import REPAIR_RAISED_EDIT_FLAG, repair_flag_refusal
from image_correction.merged_vlm_service import MergedStep
from image_correction.requirement_ledger import (
    FoldedFragment,
    flagged_event_spans,
    repair_raises_edit_command,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    REPAIR_DROPPED_REQUIREMENT_CODE,
    FirstReplyBindings,
    PlannerImage,
    RequirementPlanningInvocation,
    _hold_repair_to_first_reply,
    _trusted,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.merged_vlm_service_doubles import step_for
from tests.unit.test_contracts import valid_request
from tests.unit.test_requirement_planner import PlannerProviderKind, ScriptedProvider

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
PROMPT = "Add a dog catching a ball"
IMAGE_DATA = b"\x89PNG\r\n\x1a\nmarker-image"
SOURCE = PlannerImage(
    image_id="source-image",
    sha256=hashlib.sha256(IMAGE_DATA).hexdigest(),
    media_type="image/png",
    width=8,
    height=8,
    data=IMAGE_DATA,
)
TRUSTED = "dog catching ball"
TRUSTED_ROWS = (
    ("entity", 0, 3, "object_add", False, None),
    ("entity", 13, 17, "object_add", False, None),
)
ENTITIES = (
    ("entity", 4, 9, "object_add", False, None),
    ("entity", 19, 25, "object_add", False, None),
)


def event(flagged: bool) -> shapes.Row:
    return ("event", 10, 18, "object_add", flagged, (0, 1))


# --- the wire flag on an event --------------------------------------------------------------


def test_a_flagged_event_binds_as_an_edit_command_never_as_a_requested_edit() -> None:
    payload = shapes.payload(PROMPT, (*ENTITIES, event(True)))
    bound, _issues = resolve_planner_payload(
        shapes.envelope(PROMPT), payload, max_atomic_excerpt_units=4
    )
    (command,) = [item for item in bound if item.kind.value == "event"]
    assert command.edit_command and not command.requested_edit
    assert not any(item.edit_command for item in bound if item is not command)
    unflagged = shapes.payload(PROMPT, (*ENTITIES, event(False)))
    plain, _ = resolve_planner_payload(
        shapes.envelope(PROMPT), unflagged, max_atomic_excerpt_units=4
    )
    assert not any(item.edit_command for item in plain)


@pytest.mark.parametrize("kind", ["entity", "attribute", "count", "identity", "relation", "global"])
def test_the_flag_on_any_kind_but_a_negative_or_an_event_is_refused(kind: str) -> None:
    deps = None if kind in {"entity", "global"} else (0,)
    rows = (ENTITIES[0], (kind, 10, 18, "object_add", True, deps))
    with pytest.raises(ValidationError, match="negative or an event"):
        shapes.payload(PROMPT, rows)


def test_two_items_of_one_span_with_different_event_flags_conflict() -> None:
    rows = (*ENTITIES, event(True), event(False))
    _bound, issues = resolve_planner_payload(
        shapes.envelope(PROMPT), shapes.payload(PROMPT, rows), max_atomic_excerpt_units=4
    )
    assert "change_kind_conflict" in {issue.code for issue in issues}


def test_the_event_flag_without_the_job_marker_changes_nothing() -> None:
    flagged = shapes.ledger(PROMPT, (*ENTITIES, event(True)), edit_instruction=False)
    plain = shapes.ledger(PROMPT, (*ENTITIES, event(False)), edit_instruction=False)
    assert flagged.model_dump_json() == plain.model_dump_json()
    assert flagged.folded_fragments == ()
    assert ("event", "catching") in [(r.kind.value, r.text) for r in flagged.requirements]


def test_the_job_marker_without_the_event_flag_folds_no_event() -> None:
    ledger = shapes.ledger(PROMPT, (*ENTITIES, event(False)), edit_instruction=True)
    assert ledger.folded_fragments == ()


def test_the_flag_and_the_marker_together_fold_the_event() -> None:
    ledger = shapes.ledger(PROMPT, (*ENTITIES, event(True)), edit_instruction=True)
    assert [fragment.reason for fragment in ledger.folded_fragments] == ["edit_verb_event"]


@pytest.mark.parametrize("flagged", [False, True])
@pytest.mark.parametrize("marker", [False, True])
def test_an_event_folds_exactly_when_it_is_flagged_and_the_job_is_an_edit(
    flagged: bool, marker: bool
) -> None:
    ledger = shapes.ledger(PROMPT, (*ENTITIES, event(flagged)), edit_instruction=marker)
    kept = {r.text for r in ledger.requirements if r.kind.value == "event"}
    assert (kept == set()) is (flagged and marker)
    assert len(ledger.folded_fragments) == int(flagged and marker)


# --- the typed marker -----------------------------------------------------------------------


def test_the_request_marker_defaults_to_none_and_is_omitted_from_the_wire() -> None:
    request = CorrectionRequest.model_validate(valid_request())
    assert request.edit_job is None and request.edit_instruction is False
    assert "edit_job" not in json.loads(request.model_dump_json())
    assert "edit_job" not in request.model_dump(mode="python")


def test_the_request_marker_round_trips_and_only_its_one_value_is_accepted() -> None:
    request = CorrectionRequest.model_validate(valid_request(edit_job="edit-v1"))
    assert request.edit_instruction is True
    assert json.loads(request.model_dump_json())["edit_job"] == "edit-v1"
    assert CorrectionRequest.model_validate_json(request.model_dump_json()) == request
    for bad in ("edit-v2", "", True, 1, "EDIT-V1"):
        with pytest.raises(ValidationError):
            CorrectionRequest.model_validate(valid_request(edit_job=bad))


def _keywords(path: str, callee: str) -> list[dict[str, ast.expr]]:
    tree = ast.parse((SRC / path).read_text("utf-8"))
    return [
        {k.arg: k.value for k in node.keywords if k.arg}
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == callee
    ]


def test_only_the_images_edit_entry_sets_the_marker() -> None:
    (edit,) = _keywords("edit_e2e_service.py", "CorrectionRequest")
    assert isinstance(edit["edit_job"], ast.Constant) and edit["edit_job"].value == "edit-v1"
    for path in sorted(SRC.rglob("*.py")):
        if path.name in {"edit_e2e_service.py", "contracts.py"}:
            continue
        # The relative path, not the bare name: a module in a subpackage (``test_ui/app.py``)
        # is not at ``SRC / name`` (T-INTEG-1106: the test-ui package arrived after this test).
        for keywords in _keywords(path.relative_to(SRC).as_posix(), "CorrectionRequest"):
            assert "edit_job" not in keywords, path.name
    (generation,) = _keywords("generation_correction.py", "CorrectionRequest")
    assert "edit_job" not in generation


# --- the invocation and the merged step require the job kind ---------------------------------


def _invocation_arguments() -> dict[str, Any]:
    return {
        "request_id": "marker-1",
        "allow_cloud": False,
        "original_prompt": shapes.envelope(PROMPT),
        "source_image": None,
    }


def test_the_planning_invocation_requires_a_strict_job_kind() -> None:
    with pytest.raises(ValidationError, match="edit_instruction"):
        RequirementPlanningInvocation(**_invocation_arguments())
    for bad in ("yes", 1, None):
        with pytest.raises(ValidationError):
            RequirementPlanningInvocation(
                edit_instruction=bad,  # type: ignore[arg-type]
                **_invocation_arguments(),
            )
    for good in (True, False):
        work = RequirementPlanningInvocation(edit_instruction=good, **_invocation_arguments())
        assert work.edit_instruction is good


def test_a_merged_step_checks_the_job_kind() -> None:
    assert step_for().edit_instruction is False
    edit = step_for(mode="edit", source_image=SOURCE, edit_instruction=True)
    assert isinstance(edit, MergedStep) and edit.edit_instruction is True
    with pytest.raises(TypeError, match="edit_instruction"):
        step_for(edit_instruction=1)
    with pytest.raises(ValueError, match="only an edit call"):
        step_for(mode="generate", edit_instruction=True)


# --- the repair hold ------------------------------------------------------------------------


def _fragment(start: int, end: int, *, respan: bool = False) -> FoldedFragment:
    if respan:
        return FoldedFragment(
            reason="requested_edit_negative_respan",
            kind=RequirementKind.NEGATIVE,
            start=start,
            end=end,
            kept_start=start + 1,
            kept_end=end,
            change_kind=ChangeKind.OBJECT_REMOVE,
        )
    return FoldedFragment(
        reason="edit_verb_event",
        kind=RequirementKind.EVENT,
        start=start,
        end=end,
        change_kind=ChangeKind.OBJECT_ADD,
    )


def test_a_repair_may_keep_a_fold_of_a_flagged_event_and_never_raise_one() -> None:
    first = frozenset({(10, 18)})
    assert not repair_raises_edit_command(first, [_fragment(10, 18)])
    assert repair_raises_edit_command(first, [_fragment(0, 3)])
    assert repair_raises_edit_command(frozenset(), [_fragment(10, 18)])
    assert not repair_raises_edit_command(frozenset(), [])
    # A negative respan is the Q2A fold: the negative's own flag is held by repair_raises_edit_flag.
    assert not repair_raises_edit_command(frozenset(), [_fragment(0, 18, respan=True)])


def test_the_flagged_event_spans_of_a_reply_are_its_flagged_events_only() -> None:
    flagged = shapes.payload(PROMPT, (*ENTITIES, event(True)))
    plain = shapes.payload(PROMPT, (*ENTITIES, event(False)))
    original = shapes.envelope(PROMPT)
    assert flagged_event_spans(original, flagged, max_atomic_excerpt_units=4) == {(10, 18)}
    assert flagged_event_spans(original, plain, max_atomic_excerpt_units=4) == frozenset()
    assert flagged_event_spans(original, None, max_atomic_excerpt_units=4) == frozenset()


def _bindings(events: frozenset[tuple[int, int]]) -> FirstReplyBindings:
    return FirstReplyBindings(
        obligations=frozenset(),
        entity_kinds=frozenset(),
        flagged_negatives=frozenset(),
        text_carriers=None,
        flagged_events=events,
    )


def test_the_planner_hold_refuses_a_repair_that_flags_an_event_the_first_reply_did_not() -> None:
    row: shapes.Row = ("event", 4, 12, "object_add", True, (0, 1))
    repaired = shapes.ledger(TRUSTED, (*TRUSTED_ROWS, row), edit_instruction=True)
    original = shapes.envelope(TRUSTED)
    assert _trusted(repaired) and len(repaired.folded_fragments) == 1
    held = _hold_repair_to_first_reply(repaired, _bindings(frozenset()), (), original)
    assert held.coverage_verdict.value == "needs_review" and not _trusted(held)
    assert REPAIR_DROPPED_REQUIREMENT_CODE in {item.code for item in held.diagnostics}
    kept = _hold_repair_to_first_reply(repaired, _bindings(frozenset({(4, 12)})), (), original)
    assert kept == repaired


def test_the_planner_hold_ignores_events_when_the_job_is_not_an_edit() -> None:
    row: shapes.Row = ("event", 4, 12, "object_add", True, (0, 1))
    repaired = shapes.ledger(TRUSTED, (*TRUSTED_ROWS, row), edit_instruction=False)
    held = _hold_repair_to_first_reply(
        repaired, _bindings(frozenset()), (), shapes.envelope(TRUSTED)
    )
    assert _trusted(repaired) and held == repaired


def _plan_reply(flagged: bool) -> str:
    row: shapes.Row = ("event", 4, 12, "object_add", flagged, (0, 1))
    return shapes.payload(TRUSTED, (*TRUSTED_ROWS, row)).model_dump_json(exclude_none=True)


def _planned(*, edit_instruction: bool, flagged: bool) -> Any:
    service = make_requirement_planner_service(
        qwen=ScriptedProvider(PlannerProviderKind.LOCAL, [_plan_reply(flagged)]),
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    work = RequirementPlanningInvocation(
        edit_instruction=edit_instruction,
        request_id="marker-service",
        allow_cloud=False,
        original_prompt=shapes.envelope(TRUSTED),
        source_image=None,
    )
    return asyncio.run(service.plan(work)).ledger


@pytest.mark.parametrize("flagged", [False, True])
@pytest.mark.parametrize("edit_instruction", [False, True])
def test_the_planner_service_folds_only_a_flagged_event_of_an_edit_job(
    edit_instruction: bool, flagged: bool
) -> None:
    ledger = _planned(edit_instruction=edit_instruction, flagged=flagged)
    assert len(ledger.folded_fragments) == int(edit_instruction and flagged)
    assert ledger.status.value == "complete"


# --- the merged repair hold (the planner service's hold, shared by the Claude routes) -----------


@pytest.mark.parametrize(("first_flagged", "refused"), [(None, True), (False, True), (True, False)])
def test_the_merged_repair_hold_refuses_a_raised_event_flag(
    first_flagged: bool | None, refused: bool
) -> None:
    repaired = shapes.ledger(
        TRUSTED,
        (*TRUSTED_ROWS, ("event", 4, 12, "object_add", True, (0, 1))),
        edit_instruction=True,
    )
    assert len(repaired.folded_fragments) == 1
    first = (
        None
        if first_flagged is None
        else SimpleNamespace(
            plan=shapes.payload(
                TRUSTED, (*TRUSTED_ROWS, ("event", 4, 12, "object_add", first_flagged, (0, 1)))
            )
        )
    )
    verdict = repair_flag_refusal(
        shapes.envelope(TRUSTED),
        first,  # type: ignore[arg-type]
        repaired,
        max_atomic_excerpt_units=4,
    )
    assert verdict == (REPAIR_RAISED_EDIT_FLAG if refused else None)
