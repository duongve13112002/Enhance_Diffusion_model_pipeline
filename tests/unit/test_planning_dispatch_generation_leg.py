"""Decision 1052: a generation-API edit reaches the editor once without a plan.

Invariant under test: the editor is called only for a proven generation leg whose keys are all
on, with a scope the request gave or a scope recorded as ``implied``, every user reference as
uploaded, and a record that still re-verifies; the result is never a pass. Rig and its labelled
doubles: ``generation_leg_rig``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from generation_leg_rig import (
    AFTER_VIOLATION,
    FROM_GENERATION,
    IMPLIED,
    JOB,
    REFERENCES,
    LegRig,
    reference,
)
from path_b_rig import HEIGHT, SOURCE, WIDTH, mask_png
from test_automatic_mode import disposition

from image_correction import audit_service, correction_gate
from image_correction import planning_dispatch as pd
from image_correction.audit_plan import Recommendation
from image_correction.audit_service import AuditInvocation
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.deliverable_label import REASON_VERIFIER_VIOLATION_UNPLANNED
from image_correction.editor_contracts import MAX_TEXT
from image_correction.generation_correction import GenerationCorrectionError
from image_correction.openai_images_correction_route import OpenAIImagesCorrectionRouteExecutor
from image_correction.openai_images_editor import encode_route_mask
from image_correction.planning_dispatch import UnplannedDispatchRecord
from image_correction.requirement_ledger import CoverageVerdict
from image_correction.requirement_reconciliation import PLAN_OPEN_QUESTIONS_REASON
from tests.unit.test_user_reference_audit import _replies

Kind = CorrectionArtifactKind
State = CorrectionJobState
BOTH = (FROM_GENERATION, IMPLIED)
IMPLIED_REASON = "planning_dispatch_unplanned_implied"
GLOBAL_REASON = "planning_dispatch_unplanned_global"


def needs_human(invocation: AuditInvocation) -> list[str]:
    """The auditor sees the coat differ but proposes no edit it can bind to the source."""

    first, second = (json.loads(item) for item in _replies(invocation))
    next(iter(second.values())).update(
        action="needs_human", selection="all", source_concept="", source_selector_box_xyxy_norm=[]
    )
    return [json.dumps(first), json.dumps(second)]


def hidden_target(invocation: AuditInvocation) -> list[str]:
    """The auditor cannot see the entity whose attribute the user wants changed."""

    first, second = (json.loads(item) for item in _replies(invocation))
    first["r0"].update(
        answer="cannot tell - hidden",
        source_selection="uncertain",
        source_concept="",
        source_selector_box_xyxy_norm=[],
    )
    next(iter(second.values())).update(
        selection="all", source_concept="", source_selector_box_xyxy_norm=[]
    )
    return [json.dumps(first), json.dumps(second)]


def missing_attribute(invocation: AuditInvocation) -> list[str]:
    """The entity is visible but the attribute to change is reported missing, not different."""

    first, second = _replies(invocation)
    rows = json.loads(first)
    rows["r1"]["answer"] = "no - missing"
    return [json.dumps(rows), second]


def record_of(rig: LegRig) -> UnplannedDispatchRecord:
    (item,) = rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH)
    return UnplannedDispatchRecord.model_validate_json(rig.store.read_artifact(item.artifact_id))


def first_stop(rig: LegRig) -> list[str]:
    (item,) = rig.artifacts(JOB, Kind.PLANNING_EVIDENCE)
    return json.loads(rig.store.read_artifact(item.artifact_id))["reason_codes"]


async def reasons(rig: LegRig) -> list[str]:
    assert await rig.dispatcher.wait_job_idle(JOB)
    return disposition(rig.store, JOB)["reason_codes"]


async def stopped(rig: LegRig, outcome: Any) -> list[str]:
    """The job failed with no image, no record and no request to the editor."""

    codes = await reasons(rig)
    assert outcome.state == State.FAILED.value and not outcome.passed
    assert outcome.delivered_sha256 is None
    assert rig.editor.calls == []
    assert rig.artifacts(JOB, Kind.DELIVERABLE) == []
    return codes


async def sent_once(rig: LegRig, outcome: Any, reason: str) -> None:
    """Exactly one request, carrying the user's own bytes and text, that never passed."""

    codes = await reasons(rig)
    assert codes[0] == reason, codes
    ((request, _instruction),) = rig.editor.calls
    assert request.source.data == SOURCE
    assert tuple(item.image.data for item in request.references) == tuple(
        item.data for item in REFERENCES
    )
    assert [item.subject for item in request.references] == ["sample 1", "sample 2"]
    assert [item.change_instruction for item in request.edits] == [rig.prompt]
    assert (outcome.state, outcome.reason_code) == (State.COMPLETED_UNVERIFIED.value, reason)
    assert outcome.passed is False
    assert outcome.delivered_sha256 not in (None, outcome.source_sha256)
    assert reason in outcome.delivered_label["reason_codes"]
    assert disposition(rig.store, JOB)["passed_automated_checks"] is False


# Acceptance 1: a plan of the real assembler.


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_a_real_assembled_plan_reaches_the_editor_once_with_both_references(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool
) -> None:
    plans: list[dict[str, Any]] = []
    real = audit_service.assemble_audit_plan

    def spy(*args: Any, **kwargs: Any) -> Any:
        plans.append(real(*args, **kwargs))
        return plans[-1]

    monkeypatch.setattr(audit_service, "assemble_audit_plan", spy)
    # An explicit scope needs no implied-scope key.
    keys = (FROM_GENERATION,) if explicit else BOTH
    rig = LegRig(project_tmp, monkeypatch, keys=keys, replies=needs_human)
    outcome = await rig.correct(edit_scope="whole_image" if explicit else None)

    assert plans and len(rig.transport.calls) == 2
    # The service validated this very payload into the plan the gate read.
    assert plans[-1]["recommendation"] == Recommendation.REVIEW.value
    assert plans[-1]["open_questions"]
    assert first_stop(rig) == [PLAN_OPEN_QUESTIONS_REASON, "attribute_grounding_mismatch"]
    await sent_once(rig, outcome, GLOBAL_REASON if explicit else IMPLIED_REASON)
    record = record_of(rig)
    assert record.descriptor.scope == ("global_edit" if explicit else "implied")
    assert record.descriptor.generation_keys == (
        (pd.KEY_UNPLANNED_FROM_GENERATION,)
        if explicit
        else (pd.KEY_UNPLANNED_FROM_GENERATION, pd.KEY_IMPLIED_WHOLE_IMAGE_SCOPE)
    )
    assert tuple(item.sha256 for item in record.descriptor.references) == tuple(
        item.sha256 for item in REFERENCES
    )
    # The profile's own permission is never written as a grant of the user.
    request = rig.request()
    assert request.policy.allow_global_edit is False
    assert (pd.GENERATION_EDIT_SCOPE_KEY in request.upstream_metadata) is explicit
    await rig.close()


# Acceptance 2: groups B, C and D, and each key off.


async def _untrusted(rig: LegRig) -> Any:
    ledger = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    return await rig.correct(ledger=ledger)


@pytest.mark.asyncio
async def test_an_untrusted_generation_ledger_reaches_the_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    await sent_once(rig, await _untrusted(rig), IMPLIED_REASON)
    assert first_stop(rig) == ["prior_ledger_untrusted"]
    assert rig.transport.calls == []
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replies", "detail"),
    [
        (needs_human, "attribute_grounding_mismatch"),
        (missing_attribute, "attribute_target_not_visible"),
    ],
)
async def test_an_open_question_with_a_listed_detail_reaches_the_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, replies: Any, detail: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch, replies=replies)
    outcome = await rig.correct()
    assert first_stop(rig) == [PLAN_OPEN_QUESTIONS_REASON, detail]
    await sent_once(rig, outcome, IMPLIED_REASON)
    await rig.close()


def _plan_lacks_the_violation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Labelled double of one gate predicate: the assembled plan does not carry an attested row.
    monkeypatch.setattr(correction_gate, "_unplanned_attested_violations", lambda *_: ("r1",))


@pytest.mark.asyncio
async def test_a_violation_the_plan_lacks_reaches_the_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _plan_lacks_the_violation(monkeypatch)
    rig = LegRig(project_tmp, monkeypatch, keys=(*BOTH, AFTER_VIOLATION), replies=_replies)
    await sent_once(rig, await rig.correct(), IMPLIED_REASON)
    assert first_stop(rig) == [REASON_VERIFIER_VIOLATION_UNPLANNED]
    assert record_of(rig).descriptor.generation_keys[-1] == pd.KEY_AFTER_UNPLANNED_VIOLATION
    await rig.close()


GROUPS = ["untrusted", "open_questions", "violation"]


async def _run_group(rig: LegRig, group: str) -> Any:
    return await (_untrusted(rig) if group == "untrusted" else rig.correct())


@pytest.mark.asyncio
@pytest.mark.parametrize("group", GROUPS)
@pytest.mark.parametrize(
    ("keys", "added"),
    [((), pd.REFUSED_TRIGGER), ((FROM_GENERATION,), pd.REFUSED_SCOPE_MISSING)],
)
async def test_each_key_off_keeps_todays_stop(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    group: str,
    keys: tuple[str, ...],
    added: str,
) -> None:
    if group == "violation":
        _plan_lacks_the_violation(monkeypatch)
        # Its own key is off in each run: turn on every other one the second time.
        keys = BOTH if keys else ()
    rig = LegRig(
        project_tmp,
        monkeypatch,
        keys=keys,
        replies={"open_questions": needs_human, "violation": _replies}.get(group),
    )
    codes = await stopped(rig, await _run_group(rig, group))
    today = (
        REASON_VERIFIER_VIOLATION_UNPLANNED if group == "violation" else "planning_requires_review"
    )
    # The violation stop is not even tried without its key, so its record gains no code.
    assert codes == [today, *([] if group == "violation" else [added])]
    assert rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH) == []
    await rig.close()


@pytest.mark.asyncio
async def test_the_violation_key_alone_does_not_imply_a_scope(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _plan_lacks_the_violation(monkeypatch)
    rig = LegRig(
        project_tmp, monkeypatch, keys=(FROM_GENERATION, AFTER_VIOLATION), replies=_replies
    )
    codes = await stopped(rig, await rig.correct())
    assert codes == [REASON_VERIFIER_VIOLATION_UNPLANNED, pd.REFUSED_SCOPE_MISSING]
    await rig.close()


@pytest.mark.asyncio
async def test_the_path_b_key_off_reads_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, key=False)
    monkeypatch.setattr(
        rig.runtime, "_load_unplanned_inputs", lambda _job: pytest.fail("inputs were loaded")
    )
    assert await stopped(rig, await _untrusted(rig)) == ["planning_requires_review"]
    await rig.close()


# Stops that stay stops with every key on.

ALL = (*BOTH, AFTER_VIOLATION)


@pytest.mark.asyncio
async def test_an_ambiguous_reference_role_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(
        project_tmp, monkeypatch, keys=ALL, replies=lambda audit: _replies(audit, ambiguous=True)
    )
    codes = await stopped(rig, await rig.correct(edit_scope="whole_image"))
    assert codes == ["audit_reference_role_ambiguous", pd.REFUSED_TRIGGER]
    await rig.close()


@pytest.mark.asyncio
async def test_a_required_row_that_could_not_be_observed_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ``observation_unresolved`` is a listed detail of an open-question stop, never a trigger.
    rig = LegRig(project_tmp, monkeypatch, keys=ALL, replies=hidden_target)
    codes = await stopped(rig, await rig.correct(edit_scope="whole_image"))
    assert first_stop(rig)[0] == "observation_unresolved"
    assert codes == ["planning_requires_review", pd.REFUSED_TRIGGER]
    await rig.close()


@pytest.mark.asyncio
async def test_a_job_with_a_plan_still_takes_the_planned_path(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=ALL, replies=_replies)
    outcome = await rig.correct()
    # The rig has no authorizer: a planned job ends there and never as a plan-less dispatch.
    assert outcome.reason_code == "automatic_authorizer_unavailable"
    assert rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH) == [] and rig.editor.calls == []
    await rig.close()


@pytest.mark.asyncio
async def test_a_scope_above_the_deployment_ceiling_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, global_edit=False)
    ledger = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    outcome = await rig.correct(ledger=ledger, edit_scope="whole_image")
    assert pd.REFUSED_GLOBAL_NOT_PERMITTED in await stopped(rig, outcome)
    await rig.close()


@pytest.mark.asyncio
async def test_a_picture_prompt_is_not_sent_as_an_instruction(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    ledger = rig.ledger.model_copy(
        update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW, "edit_job": None}
    )
    outcome = await rig.correct(
        ledger=ledger, edit_instruction=False, user_references=(), edit_reference_plan=None
    )
    assert pd.REFUSED_NOT_EDIT_JOB in await stopped(rig, outcome)
    await rig.close()


# The user's references: sent as uploaded or not at all.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route",
    [
        # One pixel less than each reference has: the planned path would downscale it.
        {"reference_max_pixels": WIDTH * HEIGHT - 1},
        {"max_raw_reference_pixels": WIDTH * HEIGHT - 1, "reference_max_pixels": 100},
        {"reference_free": True},
    ],
)
async def test_a_reference_the_route_cannot_send_as_uploaded_stops_the_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, route: dict[str, Any]
) -> None:
    rig = LegRig(project_tmp, monkeypatch, **route)
    assert pd.REFUSED_REFERENCES_UNFIT in await stopped(rig, await _untrusted(rig))
    await rig.close()


@pytest.mark.asyncio
async def test_one_reference_over_the_route_limit_stops_the_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    limit = rig.capabilities.max_reference_images
    # The executor holds the qualified limit; one less leaves the second reference over it.
    rig.executor._capabilities = rig.capabilities.model_copy(update={"max_reference_images": 1})
    assert limit >= len(REFERENCES)
    assert pd.REFUSED_REFERENCES_UNFIT in await stopped(rig, await _untrusted(rig))
    await rig.close()


@pytest.mark.asyncio
async def test_references_over_the_listener_pixel_total_stop_the_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    total = sum(WIDTH * HEIGHT for _ in REFERENCES)
    rig.executor._listener.max_total_reference_pixels = total - 1
    assert pd.REFUSED_REFERENCES_UNFIT in await stopped(rig, await _untrusted(rig))
    await rig.close()


# The route has a native mask transport, so a whole-image edit sends a full-canvas mask, and the
# client counts it as encoded for the wire.
FULL_MASK = encode_route_mask(
    mask_png((0, 0, WIDTH, HEIGHT)), encoding="openai_alpha", width=WIDTH, height=HEIGHT
)
SENT_BYTES = len(SOURCE) + sum(len(item.data) for item in REFERENCES) + len(FULL_MASK)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        (
            "max_input_image_bytes",
            max(len(SOURCE), len(FULL_MASK), *(len(item.data) for item in REFERENCES)),
        ),
        ("max_input_pixels", WIDTH * HEIGHT),
        ("max_total_input_bytes", SENT_BYTES),
    ],
)
async def test_a_reference_over_a_client_limit_stops_before_the_record(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: int
) -> None:
    """The client's own limits, at the limit and one below it: no record and no request."""

    for limit, fits in ((value, True), (value - 1, False)):
        root = project_tmp / str(limit)
        root.mkdir()
        rig = LegRig(root, monkeypatch)
        config = rig.executor._config
        rig.executor._config = config.model_copy(update={field: limit})
        if fits:
            assert _settle_untrusted(rig).state is State.CANDIDATE_QUEUED
        else:
            settled = _settle_untrusted(rig)
            assert settled.state is State.FAILED
            assert pd.REFUSED_REFERENCES_UNFIT in disposition(rig.store, JOB)["reason_codes"]
            assert rig.editor.calls == [] and rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH) == []
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Make the coat match image 2", pd.REFUSED_PROMPT_UNFIT),
        ("Make the coat green " + "x" * MAX_TEXT, pd.REFUSED_PROMPT_UNFIT),
    ],
    ids=["names_an_image_by_number", "too_long"],
)
async def test_text_the_route_cannot_carry_as_written_stops_the_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, text: str, code: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    _settle_untrusted(rig, text)
    assert code in disposition(rig.store, JOB)["reason_codes"]
    assert rig.editor.calls == [] and rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH) == []
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    ["Đổi áo — cafe\u0301 “Sale” 👩‍🎨", "Đổi áo — caf\u00e9 “Sale” 👩‍🎨"],
    ids=["decomposed", "composed"],
)
async def test_unicode_text_is_sent_unchanged(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    queued = _settle_untrusted(rig, text)
    final = await rig.run(queued)
    assert final.state is State.COMPLETED_UNVERIFIED
    ((request, _instruction),) = rig.editor.calls
    assert [item.change_instruction for item in request.edits] == [text]
    await rig.close()


def _settle_untrusted(rig: LegRig, prompt: str | None = None) -> Any:
    """Queue one stored generation-leg job without the dispatcher, so a test can act between
    the record and the send. The request is the one the real corrector builds."""

    envelope, _prior = rig.corrector._build(rig.handoff(), JOB)
    request = envelope.request
    rig.planning(
        JOB,
        mask=None,
        original_prompt=rig.prompt if prompt is None else prompt,
        upstream_metadata=request.upstream_metadata,
        policy={name: getattr(request.policy, name) for name in type(request.policy).model_fields},
    )
    rig.runtime.store_user_references(JOB, REFERENCES)
    return rig.settle(JOB, "prior_ledger_untrusted", generation_leg=True)


# Between the record and the send.


def _edit_record(rig: LegRig, change: Callable[[dict[str, Any]], None]) -> None:
    (item,) = rig.artifacts(JOB, Kind.UNPLANNED_DISPATCH)
    raw = json.loads(rig.store.read_artifact(item.artifact_id))
    change(raw["descriptor"])
    rig.replace_bytes(JOB, Kind.UNPLANNED_DISPATCH, json.dumps(raw).encode())


def _reversed(rig: LegRig) -> None:
    _edit_record(rig, lambda row: row["references"].reverse())


def _duplicated(rig: LegRig) -> None:
    _edit_record(rig, lambda row: row["references"].append(row["references"][0]))


def _missing(rig: LegRig) -> None:
    _edit_record(rig, lambda row: row["references"].pop())


def _renamed(rig: LegRig) -> None:
    _edit_record(rig, lambda row: row["references"][0].update(subject="another role"))


def _scope_claimed(rig: LegRig) -> None:
    # An implied scope rewritten as the user's own.
    _edit_record(rig, lambda row: row.update(scope="global_edit"))


def _key_dropped(rig: LegRig) -> None:
    _edit_record(rig, lambda row: row["generation_keys"].pop())


def _swapped_bytes(rig: LegRig) -> None:
    first = rig.artifacts(JOB, Kind.USER_REFERENCE_IMAGE)[0]
    real = rig.store.read_artifact
    other = reference(3).data

    def tampered(artifact_id: str, *args: Any, **kwargs: Any) -> bytes:
        return other if artifact_id == first.artifact_id else real(artifact_id, *args, **kwargs)

    rig.store.read_artifact = tampered


def _extra_image(rig: LegRig) -> None:
    rig.store.add_artifact(JOB, Kind.USER_REFERENCE_IMAGE, "image/png", reference(3).data)


def _second_record(rig: LegRig) -> None:
    rig.store.add_artifact(JOB, Kind.UNPLANNED_DISPATCH, "application/json", b"{}")


TAMPERS = [
    _reversed,
    _duplicated,
    _missing,
    _renamed,
    _scope_claimed,
    _key_dropped,
    _swapped_bytes,
    _extra_image,
    _second_record,
]


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", TAMPERS)
async def test_a_change_after_the_record_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, tamper: Callable[[LegRig], None]
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    queued = _settle_untrusted(rig)
    assert queued.state is State.CANDIDATE_QUEUED
    tamper(rig)
    final = await rig.run(queued)
    assert final.state is State.FAILED and rig.editor.calls == []
    assert pd.REFUSED_RECORD_INVALID in disposition(rig.store, JOB)["reason_codes"]
    assert rig.artifacts(JOB, Kind.DELIVERABLE) == []
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["resized", "dropped", "swapped"])
async def test_a_reference_changed_on_the_way_out_is_not_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    real = OpenAIImagesCorrectionRouteExecutor._send

    def late(self: Any, attempt: Any, request: Any, instruction: Any) -> Any:
        first, second = request.references
        if change == "resized":
            smaller = reference(1, (WIDTH // 2, HEIGHT // 2))
            image = first.image
            descriptor = image.descriptor.model_copy(
                update={
                    "sha256": smaller.sha256,
                    "byte_count": len(smaller.data),
                    "size": image.descriptor.size.model_copy(
                        update={"width": WIDTH // 2, "height": HEIGHT // 2}
                    ),
                }
            )
            changed = image.model_copy(update={"data": smaller.data, "descriptor": descriptor})
            references = (first.model_copy(update={"image": changed}), second)
        else:
            references = (first,) if change == "dropped" else (second, first)
        return real(
            self, attempt, request.model_copy(update={"references": references}), instruction
        )

    monkeypatch.setattr(OpenAIImagesCorrectionRouteExecutor, "_send", late)
    final = await rig.run(_settle_untrusted(rig))
    assert final.state is State.FAILED and rig.editor.calls == []
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "off", [pd.KEY_UNPLANNED_FROM_GENERATION, pd.KEY_IMPLIED_WHOLE_IMAGE_SCOPE]
)
async def test_a_restart_with_a_key_off_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    queued = _settle_untrusted(rig)
    keys = rig.settings.planning_dispatch_generation_keys
    rig.settings = replace(rig.settings, planning_dispatch_generation_keys=keys - {off})
    rig.install((rig.route,))
    final = await rig.run(queued)
    assert final.state is State.FAILED and rig.editor.calls == []
    assert pd.REFUSED_RECORD_INVALID in disposition(rig.store, JOB)["reason_codes"]
    await rig.close()


@pytest.mark.asyncio
async def test_a_queued_job_runs_once_after_a_restart_and_never_again(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    queued = _settle_untrusted(rig)
    rig.install((rig.route,))
    final = await rig.run(queued)
    assert final.state is State.COMPLETED_UNVERIFIED
    with pytest.raises(Exception, match="not queued"):
        await rig.runtime._candidates.run_until_pause(JOB, expected_etag=final.etag)
    assert len(rig.editor.calls) == 1
    await rig.close()


@pytest.mark.asyncio
async def test_a_cancel_before_the_send_calls_no_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    queued = _settle_untrusted(rig)
    job = rig.store.request_cancel(JOB, expected_etag=queued.etag)
    if not job.state.is_terminal:
        job = await rig.runtime.run_candidates(JOB, expected_etag=job.etag)
    assert job.state is State.CANCELLED
    assert rig.editor.calls == [] and rig.artifacts(JOB, Kind.DELIVERABLE) == []
    await rig.close()


# A scope that is not the user's own.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"edit_scope": "region"},
        {"edit_scope": "implied"},
        {"edit_scope": ""},
    ],
)
async def test_the_corrector_refuses_a_scope_it_cannot_bind(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    with pytest.raises(GenerationCorrectionError, match="edit_scope_binding_mismatch"):
        rig.corrector._build(rig.handoff(**changes), JOB)
    # A prompt that describes a picture has no edit to scope.
    picture = rig.ledger.model_copy(update={"edit_job": None})
    plain = rig.handoff(
        ledger=picture, edit_instruction=False, user_references=(), edit_scope="whole_image"
    )
    with pytest.raises(GenerationCorrectionError, match="edit_scope_binding_mismatch"):
        rig.corrector._build(plain, JOB)
    await rig.close()


@pytest.mark.asyncio
async def test_forged_generation_metadata_on_the_http_entry_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    envelope, _prior = rig.corrector._build(rig.handoff(edit_scope="whole_image"), JOB)
    with pytest.raises(ValueError, match="reserved for in-process"):
        await rig.dispatcher.submit(envelope, SOURCE, "actor-1", edit_entry=True)
    metadata = {
        key: value
        for key, value in envelope.request.upstream_metadata.items()
        if key != pd.GENERATION_EDIT_SCOPE_KEY and not key.startswith("edit_reference")
    }
    for scope in ({pd.GENERATION_EDIT_SCOPE_KEY: "whole_image"}, {}):
        forged = envelope.model_copy(
            update={
                "request": envelope.request.model_copy(
                    update={
                        "request_id": "caller-job",
                        "upstream_metadata": {**metadata, **scope},
                    }
                )
            }
        )
        if scope:
            with pytest.raises(ValueError, match="generation edit scope"):
                await rig.dispatcher.submit(forged, SOURCE, "actor-1", edit_entry=True)
        # Without the scope key the forged job id is still not a generation leg.
        assert not pd.is_generation_leg("caller-job", forged.request.upstream_metadata)
    assert rig.editor.calls == [] and rig.store.get_job(JOB) is None
    await rig.close()


@pytest.mark.asyncio
async def test_a_caller_job_with_forged_metadata_is_refused_at_admission(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=ALL)
    rig.planning(
        "caller-job",
        mask=None,
        policy={"allow_global_edit": True},
        upstream_metadata={
            pd.GENERATION_JOB_METADATA_KEY: JOB.removesuffix("-correction"),
            pd.GENERATION_EDIT_SCOPE_KEY: "whole_image",
        },
    )
    settled = rig.settle("caller-job")
    assert settled.state is State.FAILED and rig.editor.calls == []
    assert pd.REFUSED_GENERATION_LEG in disposition(rig.store, "caller-job")["reason_codes"]
    await rig.close()
