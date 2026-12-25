"""Decisions 1065 and 1066: three more stops reach the editor once without a plan.

Invariant under test: an editor call happens only when the stop is in the closed list, every
behaviour that admitted it is named by its key in the record and still on when the request is
sent, and the text sent is the user's typed instruction byte for byte. Rigs and their labelled
doubles: ``path_b_rig``, ``generation_leg_rig`` and the planner double of the 1050 tests.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from generation_leg_rig import FROM_GENERATION, IMPLIED, JOB, REFERENCES, LegRig
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import HEIGHT, MASK, PROMPT, SOURCE, WIDTH, Rig
from test_automatic_mode import disposition
from test_planning_dispatch_generation_leg import first_stop, hidden_target, sent_once

from image_correction import planning_dispatch as pd
from image_correction.correction_gate import prior_edit_intent_matches
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.generation_correction import GenerationCorrectionError
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission, PlanlessEditOptions
from image_correction.generation_planning import PLANNER_SAFETY_BLOCKED, edit_reply_unusable
from image_correction.generation_resume import (
    PLAN_UNAVAILABLE,
    ResumeRefusedError,
    plan_document,
)
from image_correction.merged_vlm_generation import MergedGenerationStep
from image_correction.merged_vlm_service import STAGE_DEADLINE
from image_correction.openai_images_editor import encode_route_mask
from image_correction.planner_attribution import DEADLINE_DIAGNOSTIC
from image_correction.planning_dispatch import UnplannedDispatchRecord
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import (
    LEDGER_CONTRACT_VERSION,
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.requirement_planner import PlannerProviderError
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.merged_vlm_escalation_doubles import RouteDouble
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TARGET,
    TransportDouble,
    fast_planning,
    service_for,
)
from tests.unit.test_generation_batch_e1_pipeline import ACTOR, image
from tests.unit.test_generation_edit_scope import not_passed_settings
from tests.unit.test_generation_original_dispatch_1050 import (
    EXTERNAL,
    HAIKU,
    NOT_JSON,
    ORIGINAL,
    REFUSED_PAYLOAD,
    QwenDouble,
    RecordingGenerator,
    ScriptedLocal,
    attempt_of,
    keys,
    local_pipeline,
    owned,
    plain_ledger,
    qwen_provider,
    unavailable,
)

Kind = CorrectionArtifactKind
State = CorrectionJobState
UNOBSERVED = "after_unobserved_target"
CARRY = "carry_unsent_inputs"
UNUSABLE = "after_unusable_planner_reply"
LEG = (FROM_GENERATION, IMPLIED)
STOP = pd.TRIGGER_TARGET_UNOBSERVED
# A row read as satisfied that depends on the unseen one; a detail of this stop alone.
DEPENDENT = "observation_dependency_conflict"
ENHANCED = "A cinematic scene that nobody asked the editor to paint."
SELECTIONS = {"style_1066": "selection-marker-77"}
JOB_ID = "stop-1066"


def record_of(rig: Rig, job_id: str) -> UnplannedDispatchRecord:
    (item,) = rig.artifacts(job_id, Kind.UNPLANNED_DISPATCH)
    return UnplannedDispatchRecord.model_validate_json(rig.store.read_artifact(item.artifact_id))


def kept(rig: Rig) -> list[str]:
    """The job stopped: no record, no image and no request to the editor."""

    job = rig.store.get_job(JOB_ID)
    assert job is not None and job.state is State.FAILED
    assert rig.editor.calls == [] and rig.artifacts(JOB_ID, Kind.UNPLANNED_DISPATCH) == []
    return disposition(rig.store, JOB_ID)["reason_codes"]


async def ran_once(rig: Rig, job: Any) -> tuple[Any, Any]:
    """Exactly one request, with the user's typed text alone, that ends unverified."""

    final = await rig.run(job)
    assert final.state is State.COMPLETED_UNVERIFIED
    ((request, instruction),) = rig.editor.calls
    assert [item.change_instruction for item in request.edits] == [PROMPT]
    assert [item.text for item in request.requirements] == [PROMPT]
    ended = disposition(rig.store, JOB_ID)
    assert ended["gate_id"] == "G40" and ended["passed_automated_checks"] is False
    return request, instruction


def turned_off(rig: Rig, name: str) -> None:
    """A restart whose profile has this one extension key off."""

    left = rig.settings.planning_dispatch_extension_keys - {f"correction.planning_dispatch.{name}"}
    rig.settings = replace(rig.settings, planning_dispatch_extension_keys=left)
    rig.install((rig.route,))


# Stop 1: the audit could not observe a required row.


@pytest.mark.asyncio
@pytest.mark.parametrize("details", [(), ("edit_proposal_missing",)])
async def test_an_unobserved_target_is_sent_once_with_its_key(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, details: tuple[str, ...]
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(UNOBSERVED,))
    rig.planning(JOB_ID)
    await ran_once(rig, rig.settle(JOB_ID, STOP, *details))
    record = record_of(rig, JOB_ID)
    assert record.descriptor.extension_keys == (pd.KEY_AFTER_UNOBSERVED_TARGET,)
    assert record.evidence.extension_keys == record.descriptor.extension_keys
    assert record.descriptor.unsent_inputs == ()
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("on", "codes"),
    [
        ((), (STOP,)),
        ((CARRY,), (STOP,)),
        ((UNOBSERVED,), (STOP, "observation_semantic_conflict")),
        ((UNOBSERVED,), (STOP, "predicate_participant_missing")),
        ((UNOBSERVED,), (DEPENDENT, STOP)),
        ((UNOBSERVED,), ("plan_open_questions", DEPENDENT)),
        ((UNOBSERVED,), (STOP, "audit_reference_role_ambiguous")),
        ((UNOBSERVED,), (STOP, "unlisted_code")),
        ((UNOBSERVED,), ("edit_proposal_missing", STOP)),
        ((UNOBSERVED,), ("observation_unresolved_again",)),
    ],
)
async def test_an_unobserved_stop_without_its_key_or_beside_a_conflict_stands(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, on: tuple[str, ...], codes: tuple[str, ...]
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=on)
    rig.planning(JOB_ID)
    rig.settle(JOB_ID, *codes)
    assert pd.REFUSED_TRIGGER in kept(rig)
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_the_unobserved_key_gives_no_scope(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(UNOBSERVED,))
    rig.planning(JOB_ID, mask=None)
    rig.settle(JOB_ID, STOP)
    assert pd.REFUSED_SCOPE_MISSING in kept(rig)
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", [None, "whole_image"])
async def test_a_hidden_target_of_a_generation_edit_is_sent_once(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, scope: str | None
) -> None:
    """The real audit and gate produce the stop; only the audit replies are scripted."""

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNOBSERVED), replies=hidden_target)
    outcome = await rig.correct(edit_scope=scope)
    assert first_stop(rig) == [STOP, DEPENDENT, "attribute_grounding_mismatch"]
    reason = "implied" if scope is None else "global"
    await sent_once(rig, outcome, f"planning_dispatch_unplanned_{reason}")
    assert record_of(rig, JOB).descriptor.extension_keys == (pd.KEY_AFTER_UNOBSERVED_TARGET,)
    await rig.close()


# Stop 2: an enhanced prompt or user selections beside the typed instruction.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("carried", "names"),
    [
        ({"enhanced_prompt": ENHANCED}, ("enhanced_prompt",)),
        ({"user_selections": SELECTIONS}, ("user_selections",)),
        (
            {"enhanced_prompt": ENHANCED, "user_selections": SELECTIONS},
            ("enhanced_prompt", "user_selections"),
        ),
    ],
)
async def test_carried_inputs_are_recorded_and_never_sent(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    carried: dict[str, Any],
    names: tuple[str, ...],
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(CARRY,))
    rig.planning(JOB_ID, **carried)
    request, instruction = await ran_once(rig, rig.settle(JOB_ID))
    sent = request.model_dump_json(exclude={"source", "native_mask"}) + repr(instruction)
    assert ENHANCED not in sent and SELECTIONS["style_1066"] not in sent
    descriptor = record_of(rig, JOB_ID).descriptor
    assert descriptor.unsent_inputs == names
    assert descriptor.extension_keys == (pd.KEY_CARRY_UNSENT_INPUTS,)
    assert descriptor.instruction == PROMPT
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"explicit_reference_ids": ("shirt-1",)}, pd.REFUSED_REFERENCES_NEED_PLAN),
        ({"edit_job": None}, pd.REFUSED_NOT_EDIT_JOB),
    ],
)
async def test_the_carry_key_admits_no_reference_and_no_picture_prompt(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], code: str
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(CARRY,))
    rig.planning(JOB_ID, enhanced_prompt=ENHANCED, **changes)
    rig.settle(JOB_ID)
    assert code in kept(rig)
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [(), (UNOBSERVED,)])
async def test_carried_inputs_without_their_key_keep_the_refusal(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, on: tuple[str, ...]
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=on)
    rig.planning(JOB_ID, enhanced_prompt=ENHANCED, user_selections=SELECTIONS)
    rig.settle(JOB_ID)
    assert pd.REFUSED_REFERENCES_NEED_PLAN in kept(rig)
    await rig.runtime.close()


# The record: every key it names must still be on, and it must match the stored request.


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["coordinator", "route"])
@pytest.mark.parametrize("off", [UNOBSERVED, CARRY])
async def test_a_key_turned_off_after_the_queue_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, off: str, where: str
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(UNOBSERVED, CARRY))
    rig.planning(JOB_ID, enhanced_prompt=ENHANCED)
    queued = rig.settle(JOB_ID, STOP)
    if where == "coordinator":
        turned_off(rig, off)
    else:
        resolved = rig.executor._resolved
        correction = resolved.settings.correction
        block = correction.planning_dispatch.model_copy(update={off: False})
        rig.executor._resolved = replace(
            resolved,
            settings=resolved.settings.model_copy(
                update={"correction": correction.model_copy(update={"planning_dispatch": block})}
            ),
        )
    final = await rig.run(queued)
    assert final.state is State.FAILED and rig.editor.calls == []
    assert pd.REFUSED_RECORD_INVALID in disposition(rig.store, JOB_ID)["reason_codes"]
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {"unsent_inputs": ["user_selections"]},
        {"unsent_inputs": ["user_selections", "enhanced_prompt"]},
        {"unsent_inputs": ["enhanced_prompt", "enhanced_prompt"]},
        {"unsent_inputs": [], "extension_keys": []},
        {"extension_keys": []},
        {"extension_keys": [pd.KEY_AFTER_UNUSABLE_PLANNER_REPLY]},
        {"extension_keys": [pd.KEY_AFTER_UNOBSERVED_TARGET, pd.KEY_CARRY_UNSENT_INPUTS]},
    ],
)
async def test_a_record_that_misstates_the_carried_inputs_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    rig = Rig(project_tmp, monkeypatch, generation_keys=(UNOBSERVED, CARRY))
    rig.planning(JOB_ID, enhanced_prompt=ENHANCED)
    queued = rig.settle(JOB_ID)
    document = json.loads(record_of(rig, JOB_ID).model_dump_json())
    document["descriptor"].update(change)
    if "extension_keys" in change:
        document["evidence"]["extension_keys"] = change["extension_keys"]
    rig.replace_bytes(JOB_ID, Kind.UNPLANNED_DISPATCH, json.dumps(document).encode())
    final = await rig.run(queued)
    assert final.state is State.FAILED and rig.editor.calls == []
    await rig.runtime.close()


def test_a_record_without_an_extension_keeps_its_older_bytes() -> None:
    fields = {"trigger": "planner_incomplete", "request_sha256": "a" * 64, "source": SOURCE}
    descriptor = pd.unplanned_descriptor(
        **fields,
        instruction=PROMPT,
        user_mask=MASK,
        global_grant=False,
        policy_sha256="b" * 64,
        route_id="route",
        capability_id="capability",
    )
    record = pd.unplanned_record(
        descriptor,
        first_stop_reasons=("planner_incomplete",),
        reason=pd.REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
    )
    text = record.model_dump_json()
    assert "extension_keys" not in text and "unsent_inputs" not in text


# Stop 3: a generation-API edit whose planner reply is unusable (job X03).


UNUSABLE_ON = PlanlessEditOptions(
    from_generation=True, implied_whole_image_scope=True, after_unusable_reply=True
)


def x03(
    project_tmp: Path,
    rig: LegRig,
    options: PlanlessEditOptions,
    *,
    script: tuple[Any, ...] = (REFUSED_PAYLOAD,),
    provider: Any = None,
    **switches: Any,
) -> tuple[Any, RecordingGenerator, QwenDouble]:
    """The real planner service and stages; the model reply is a labelled refused payload.

    ``script`` holds one planner reply or failure per attempt; ``provider`` replaces the Qwen
    provider for a failure its client cannot raise.
    """

    generator = RecordingGenerator()
    client = QwenDouble(list(script))
    service = local_pipeline(
        project_tmp / "generation",
        generator,
        provider or qwen_provider(client),
        settings=keys(base=not_passed_settings(), **switches),
        local_attempts=len(script),
        corrector=rig.corrector,
        planless_edit=options,
    )
    return service, generator, client


async def submitted(service: Any, references: tuple[Any, ...] = REFERENCES, **fields: Any) -> Any:
    submission = GenerationSubmission(
        PROMPT,
        n=1,
        input_image=image(SOURCE),
        user_references=tuple(image(item.data, item.subject) for item in references) or None,
        **fields,
    )
    job, _created = await service.submit(
        actor_id=ACTOR,
        idempotency_key="x03-key",
        submission=submission,
        images=(SOURCE, *(item.data for item in references)),
    )
    await service.wait_idle()
    return await service.get(ACTOR, job.job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("a1", [True, False])
@pytest.mark.parametrize("scope", [None, "whole_image"])
async def test_an_edit_with_an_unusable_planner_reply_is_sent_once(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, scope: str | None, a1: bool
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, planner = x03(project_tmp, rig, UNUSABLE_ON, a1=a1)
    job = await submitted(service, edit_scope=scope)
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED, job.record
    ((request, _instruction),) = rig.editor.calls
    assert request.source.data == SOURCE
    assert [item.change_instruction for item in request.edits] == [PROMPT]
    assert [item.image.data for item in request.references] == [item.data for item in REFERENCES]
    assert planner.calls == 1 and generator.calls == []
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    assert job.record["planner_stop"] == pd.PLANNER_STOP_UNUSABLE_REPLY
    record = record_of(rig, rig.corrector.job_id_for(job.job_id))
    assert record.evidence.first_stop_reasons == (pd.TRIGGER_PRIOR_LEDGER_UNTRUSTED,)
    assert record.descriptor.extension_keys == (pd.KEY_AFTER_UNUSABLE_PLANNER_REPLY,)
    assert record.descriptor.references and pd.KEY_UNPLANNED_FROM_GENERATION in (
        record.descriptor.generation_keys
    )
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("a1", "code"),
    [(True, "request_images_need_planner"), (False, "planner_identity_missing")],
)
@pytest.mark.parametrize(
    "options",
    [
        replace(UNUSABLE_ON, after_unusable_reply=False),
        # The key alone, without a scope the request named or the profile implies.
        replace(UNUSABLE_ON, implied_whole_image_scope=False),
        replace(UNUSABLE_ON, from_generation=False),
    ],
)
async def test_an_unusable_reply_without_its_key_or_a_scope_ends_as_today(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: PlanlessEditOptions,
    a1: bool,
    code: str,
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, _planner = x03(project_tmp, rig, options, a1=a1)
    job = await submitted(service)
    assert (job.state, job.reason_code) == (GenerationJobState.FAILED, code)
    assert rig.editor.calls == [] and generator.calls == []
    assert "planner_stop" not in job.record
    await service.aclose()
    await rig.close()


def not_answered() -> dict[str, dict[str, Any]]:
    """Planner sequences in which at least one attempt kept no reply (labelled failures)."""

    outage = unavailable("service_unavailable")
    limited = PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED)
    # The reply came back, but the failed lease close took it along: nothing is left to judge.
    lost = qwen_provider(QwenDouble([REFUSED_PAYLOAD]), close_error=unavailable("service_error"))
    return {
        "service-unavailable": {"script": (outage,)},
        "deadline-exceeded": {"script": (unavailable("deadline"),)},
        "launcher-failure": {"script": (unavailable("service_error"),)},
        "rate-limited": {"provider": ScriptedLocal(EXTERNAL, [limited])},
        "reply-then-outage": {"script": (REFUSED_PAYLOAD, outage)},
        "outage-then-reply": {"script": (outage, REFUSED_PAYLOAD)},
        "reply-lost-at-close": {"provider": lost},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(not_answered()))
async def test_a_planner_that_did_not_answer_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Decision 1066 covers an unusable reply only; every key is on here."""

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    sequence = not_answered()[case]
    service, generator, _planner = x03(project_tmp, rig, UNUSABLE_ON, **sequence)
    job = await submitted(service)
    assert (job.state, job.reason_code) == (GenerationJobState.FAILED, "planner_identity_missing")
    assert rig.editor.calls == [] and generator.calls == []
    assert "planner_stop" not in job.record
    evidence = job.record["failure_evidence"]["attempts"]
    assert len(evidence) == len(sequence.get("script", (None,)))
    assert any(item["response_sha256"] is None for item in evidence)
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
async def test_an_outage_with_the_outage_switch_of_a_picture_prompt_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    outage = (unavailable("service_unavailable"),)
    service, generator, _planner = x03(project_tmp, rig, UNUSABLE_ON, script=outage, a3=True)
    job = await submitted(service)
    assert job.state is GenerationJobState.FAILED
    assert job.reason_code == "request_images_need_planner"
    assert rig.editor.calls == [] and generator.calls == []
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script",
    [
        (NOT_JSON,),
        (REFUSED_PAYLOAD, NOT_JSON),
        (QwenClientError("truncated_response", "labelled", raw_responses=(owned("{"),)),),
    ],
    ids=["not-json", "two-refused-replies", "truncated"],
)
async def test_every_received_but_unusable_reply_is_sent_once(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, script: tuple[Any, ...]
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, planner = x03(project_tmp, rig, UNUSABLE_ON, script=script)
    job = await submitted(service)
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED, job.record
    assert job.record["planner_stop"] == pd.PLANNER_STOP_UNUSABLE_REPLY
    assert len(rig.editor.calls) == 1 and generator.calls == []
    assert planner.calls == len(script)
    await service.aclose()
    await rig.close()


def selector_conflict() -> str:
    """A readable reply whose selector binds nothing: an empty ledger, and no repair may follow."""

    place = {"segment": 0, "excerpt": "áo"}
    return json.dumps(
        {
            "contract_version": "5",
            "coverage_complete": True,
            "non_visual": [],
            "requirements": [
                {**place, "kind": "entity", "change_kind": "attribute", "atomic": True}
            ],
            "source_selectors": [
                {**place, "edit_carrier": 0, "source_target": 0, "retained_anchors": []}
            ],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("second", "calls"),
    [
        (None, 1),
        (selector_conflict(), 1),
        (NOT_JSON, 1),
        (PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE), 1),
        (PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED), 1),
        (PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED), 1),
        (PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED), 0),
    ],
    ids=["no-fresh", "conflict", "not-json", "failure", "rate-limit", "deadline", "safety"],
)
async def test_a_fresh_call_without_a_plan_never_ends_an_edit_worse_than_without_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, second: Any, calls: int
) -> None:
    """Job R01: the first reply holds no plan, its repair is skipped and one fresh call follows."""

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    script = [selector_conflict(), *(() if second is None else (second,))]
    service, generator, _planner = x03(
        project_tmp, rig, UNUSABLE_ON, provider=ScriptedLocal(HAIKU, script)
    )
    planner = service._stages._planner
    planner._primary_repair_attempts, planner._max_attempts = 1, 3
    planner._primary_fresh_attempts = len(script) - 1
    job = await submitted(service)
    # Decision 1076: only a safety block stops the edit (all shapes: test_planner_fresh_end_states).
    ended = GenerationJobState.COMPLETED_UNVERIFIED if calls else GenerationJobState.FAILED
    assert job.state is ended, job.record
    assert (job.reason_code == PLANNER_SAFETY_BLOCKED) is not bool(calls)
    assert len(rig.editor.calls) == calls and generator.calls == []
    assert ("planner_stop" in job.record) is bool(calls)
    evidence = job.record["planner_evidence" if calls else "failure_evidence"]
    recorded = [item["attempt"] for item in evidence["attempts"]]
    assert recorded == ["normal", "fresh"][: len(script)]
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("steps", "calls"),
    [
        ((MergedVlmDouble.malformed({}),), 1),
        ((MergedVlmDouble.outage(),), 0),
        (("hang",), 0),
        ((PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE),), 0),
        ((MergedVlmDouble.malformed({}), MergedVlmDouble.outage()), 0),
    ],
    ids=["refused-reply", "outage", "deadline", "no-connection", "reply-then-outage"],
)
async def test_the_merged_planner_follows_the_same_rule(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, steps: tuple[Any, ...], calls: int
) -> None:
    """The real merged service feeds the same check; only its transport is scripted."""

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, _planner = x03(project_tmp, rig, UNUSABLE_ON)
    transport = TransportDouble(steps=steps)
    limits: dict[str, Any] = {**FAST, "local_attempts": len(steps)}
    service._stages._merged = MergedGenerationStep(
        service=service_for(transport, planning=fast_planning(), **limits),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    service._stages._merged_edit_target = TARGET
    job = await submitted(service)
    assert len(transport.attempts) == len(steps)
    assert len(rig.editor.calls) == calls and generator.calls == []
    assert job.state is not GenerationJobState.COMPLETED
    assert ("planner_stop" in job.record) is bool(calls)
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
async def test_a_refused_reply_then_a_call_the_total_deadline_cut_off_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cut-off call records no attempt, so the one attempt on record has its reply."""

    client = QwenDouble([REFUSED_PAYLOAD, "block"])
    provider = qwen_provider(client)
    lease = provider._client_context

    @asynccontextmanager
    async def slow_close(deadline: float, work_deadline: float) -> AsyncIterator[Any]:
        # Labelled lease whose close, after the timed-out second call, outlasts the reserve.
        async with lease(deadline, work_deadline) as leased:
            try:
                yield leased
            finally:
                if client.calls == 2:
                    await asyncio.sleep(3600)

    provider._client_context = slow_close
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, _client = x03(
        project_tmp, rig, UNUSABLE_ON, script=(REFUSED_PAYLOAD, "block"), provider=provider
    )
    planner = service._stages._planner
    planner._timeout_seconds, planner._cleanup_timeout_seconds = 1.5, 0.1
    job = await submitted(service)
    assert client.calls == 2
    assert (job.state, job.reason_code) == (GenerationJobState.FAILED, "planner_identity_missing")
    assert rig.editor.calls == [] and generator.calls == []
    assert "planner_stop" not in job.record
    (received,) = job.record["failure_evidence"]["attempts"]
    assert received["response_sha256"] is not None
    await service.aclose()
    await rig.close()


class OverrunningRoute(RouteDouble):
    """Labelled cloud route whose repair call ignores its deadline: only the stage ends it."""

    repairs = 0

    async def complete(self, **call: Any) -> Any:
        if call["repair"]:
            self.repairs += 1
            await asyncio.sleep(3600)
        return await super().complete(**call)


@pytest.mark.asyncio
@pytest.mark.parametrize("cloud", [False, True], ids=["local", "cloud-repair"])
async def test_a_refused_merged_reply_then_a_call_the_stage_cut_off_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, cloud: bool
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    # Else the correction side refuses the cloud job itself, and no editor call proves nothing.
    rig.runtime._settings = replace(rig.runtime._settings, allow_cloud=cloud)
    service, generator, _planner = x03(project_tmp, rig, UNUSABLE_ON)
    transport = TransportDouble(steps=(MergedVlmDouble.malformed({}), "stuck"))
    route = OverrunningRoute(steps=(REFUSED_PAYLOAD,)) if cloud else None
    limits: dict[str, Any] = {**FAST, "local_attempts": 2}
    merged = MergedGenerationStep(
        service=service_for(transport, planning=fast_planning(), escalation=route, **limits),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    service._stages._merged = merged
    service._stages._merged_edit_target = TARGET
    outcomes: list[Any] = []
    run_merged = merged.service.run

    async def recorded(step: Any) -> Any:
        outcomes.append(await run_merged(step))
        return outcomes[-1]

    monkeypatch.setattr(merged.service, "run", recorded)
    job = await submitted(service, allow_cloud=cloud)
    if route is None:
        assert len(transport.attempts) == 2
    else:
        assert (len(route.calls), route.repairs, transport.attempts) == (1, 1, [])
    # The premise: the stage names the cut-off call, and the one attempt on record has its reply.
    (outcome,) = outcomes
    (received,) = outcome.attempts
    assert outcome.failure == STAGE_DEADLINE and received.response_sha256 is not None
    assert rig.editor.calls == [] and generator.calls == []
    # The merged stop without the key: the unedited source comes back and no edit was built.
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["result"]["passed"] is False and "planner_stop" not in job.record
    assert job.record["correction"]["reason"] == "edit_instruction_binding_mismatch"
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
async def test_a_resumed_plan_whose_attempt_has_no_reply_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ledger digest does not cover the attempts, so the resume check must read them.

    The ``resume`` policy refuses a job with an input image at submission, so the check is
    called directly, with the plan document of a finished job.
    """

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, _generator, _planner = x03(project_tmp, rig, UNUSABLE_ON)
    planned: list[Any] = []
    plan_stage = service._stages.plan

    async def recorded(context: Any) -> Any:
        planned.append(await plan_stage(context))
        return planned[-1]

    monkeypatch.setattr(service._stages, "plan", recorded)
    job = await submitted(service)
    (plan,) = planned
    (received,) = plan.ledger.planner_attempts
    silent = attempt_of(EXTERNAL, outcome=PlannerAttemptOutcome.PROVIDER_FAILURE)
    run = SimpleNamespace(
        record=job.record,
        job_id=job.job_id,
        submission=service._resolve(GenerationSubmission(PROMPT, input_image=image(SOURCE))),
    )

    async def restored(attempt: Any) -> Any:
        ledger = plan.ledger.model_copy(update={"planner_attempts": (attempt,)})
        assert ledger.sha256 == plan.ledger.sha256
        document = plan_document(
            job.job_id,
            ledger_json=ledger.model_dump_json(),
            provider_id=plan.planner_provider_id,
            model_id=plan.planner_model_id,
        )

        async def stored(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return document

        monkeypatch.setattr(service, "_stored_document", stored)
        return (await service._restore_plan(job, run))[0].planner_stop

    assert await restored(received) == pd.PLANNER_STOP_UNUSABLE_REPLY
    with pytest.raises(ResumeRefusedError, match=PLAN_UNAVAILABLE):
        await restored(silent)
    # Without the label the same plan is readable, so the label's own check refused it.
    run.record = {key: value for key, value in job.record.items() if key != "planner_stop"}
    assert await restored(silent) is None
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
async def test_the_correction_side_needs_the_key_as_well(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=LEG)
    service, _generator, _planner = x03(project_tmp, rig, UNUSABLE_ON, a1=True)
    job = await submitted(service)
    assert job.state is not GenerationJobState.COMPLETED and rig.editor.calls == []
    correction = rig.corrector.job_id_for(job.job_id)
    assert pd.REFUSED_TRIGGER in disposition(rig.store, correction)["reason_codes"]
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
async def test_an_unusable_reply_key_turned_off_after_the_queue_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    envelope, _prior = rig.corrector._build(empty_handoff(rig), JOB)
    assert envelope.request.upstream_metadata[pd.GENERATION_PLANNER_STOP_KEY] == (
        pd.PLANNER_STOP_UNUSABLE_REPLY
    )
    rig.planning(JOB, mask=None, upstream_metadata=dict(envelope.request.upstream_metadata))
    # The rig submits no reference image, so the metadata names none either.
    queued = rig.settle(JOB, pd.TRIGGER_PRIOR_LEDGER_UNTRUSTED, generation_leg=True)
    assert queued.state is State.CANDIDATE_QUEUED
    turned_off(rig, UNUSABLE)
    final = await rig.run(queued)
    assert final.state is State.FAILED and rig.editor.calls == []
    await rig.close()


def empty_ledger(rig: LegRig) -> RequirementLedger:
    """The ledger a refused reply leaves for this rig's own instruction."""

    return RequirementLedger(
        contract_version=LEDGER_CONTRACT_VERSION,
        ledger_id="ledger-unusable",
        original_prompt_id=rig.ledger.original_prompt_id,
        original_prompt_sha256=rig.ledger.original_prompt_sha256,
        status=LedgerStatus.NEEDS_REVIEW,
        coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        requirements=(),
        diagnostics=plain_ledger().diagnostics,
    )


def empty_handoff(rig: LegRig, **changes: Any) -> Any:
    values = {
        "ledger": empty_ledger(rig),
        "planner_stop": pd.PLANNER_STOP_UNUSABLE_REPLY,
        "user_references": (),
        "edit_reference_plan": None,
        **changes,
    }
    return rig.handoff(**values)


@pytest.mark.asyncio
async def test_only_the_label_hands_over_an_empty_ledger_and_never_a_plan(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    untrusted = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    for changes in (
        {"planner_stop": None},
        {"planner_stop": "another_stop"},
        {"edit_instruction": False},
        {"ledger": rig.ledger},
        {"ledger": untrusted},
        {"ledger": rig.ledger.model_copy(update={"edit_job": None})},
        {"ledger": untrusted.model_copy(update={"edit_job": None})},
    ):
        with pytest.raises(GenerationCorrectionError, match="edit_instruction_binding_mismatch"):
            rig.corrector._build(empty_handoff(rig, **changes), JOB)
    await rig.close()


@pytest.mark.asyncio
async def test_the_submission_and_the_gate_admit_only_an_empty_untrusted_ledger(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    labelled = rig.corrector._build(empty_handoff(rig), JOB)[0].request
    plain = labelled.model_copy(
        update={
            "upstream_metadata": {
                key: value
                for key, value in labelled.upstream_metadata.items()
                if key != pd.GENERATION_PLANNER_STOP_KEY
            }
        }
    )
    empty = empty_ledger(rig)
    trusted = {"status": LedgerStatus.COMPLETE, "coverage_verdict": CoverageVerdict.TRUSTED}
    assert prior_edit_intent_matches(labelled, empty)
    assert prior_edit_intent_matches(plain, rig.ledger)
    assert not prior_edit_intent_matches(plain, empty)
    for ledger in (
        rig.ledger,
        rig.ledger.model_copy(update={"edit_job": None}),
        # Rows of a reply that was not trusted: a plan, however weak, is not "no plan".
        rig.ledger.model_copy(
            update={"edit_job": None, "coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        ),
        empty.model_copy(update={"edit_job": "edit-v1"}),
        empty.model_copy(update=trusted),
    ):
        assert not prior_edit_intent_matches(labelled, ledger)
    picture = labelled.model_copy(update={"edit_job": None})
    assert not prior_edit_intent_matches(picture, empty)
    # Outside the generation leg the label means nothing.
    other = labelled.model_copy(update={"request_id": JOB_ID})
    assert not prior_edit_intent_matches(other, empty)
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [pd.PLANNER_STOP_UNUSABLE_REPLY, "another_stop", True])
async def test_a_planner_stop_on_any_other_job_refuses(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, value: object
) -> None:
    """A correction-API request cannot claim the generation side's label."""

    rig = Rig(project_tmp, monkeypatch, generation_keys=(FROM_GENERATION, UNUSABLE))
    rig.planning(JOB_ID, upstream_metadata={pd.GENERATION_PLANNER_STOP_KEY: value})
    rig.settle(JOB_ID)
    assert pd.REFUSED_TRIGGER in kept(rig)
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("carry", [True, False])
async def test_an_enhanced_prompt_of_a_generation_edit_is_recorded_or_stops_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, carry: bool
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, _generator, _planner = x03(
        project_tmp, rig, replace(UNUSABLE_ON, carry_unsent_inputs=carry), a1=True
    )
    enhancement = service._settings.enhancement.model_copy(update={"mode": "caller_supplied"})
    service._settings = service._settings.model_copy(update={"enhancement": enhancement})
    job = await submitted(service, enhanced_prompt=ENHANCED)
    if carry:
        assert job.record["correction"]["unsent_inputs"] == ["enhanced_prompt"]
        ((request, instruction),) = rig.editor.calls
        assert [item.change_instruction for item in request.edits] == [PROMPT]
        assert ENHANCED not in repr(instruction)
    else:
        assert job.reason_code == "request_images_need_planner" and rig.editor.calls == []
    await service.aclose()
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("block", ["likeness", "text"])
async def test_a_check_that_needs_the_planner_keeps_its_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, block: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, _generator, _planner = x03(project_tmp, rig, UNUSABLE_ON, a1=True)
    resolved = service._resolve(GenerationSubmission(PROMPT, input_image=image(SOURCE)))
    assert service._unusable_reply_dispatch(resolved) is True
    if block == "likeness":
        likeness = service._settings.likeness.model_copy(update={"block_named_persons": True})
        service._settings = service._settings.model_copy(update={"likeness": likeness})
    else:
        resolved = replace(resolved, expected_text=("Sale",))
    assert service._unusable_reply_dispatch(resolved) is False
    await service.aclose()
    await rig.close()


@pytest.mark.parametrize("outcome", list(PlannerAttemptOutcome))
def test_only_a_received_reply_with_no_plan_and_no_refusal_is_unusable(
    outcome: PlannerAttemptOutcome,
) -> None:
    listed = outcome in {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.PROVIDER_FAILURE,
    }
    fields = {
        "attempt": PlannerAttemptKind.NORMAL,
        "outcome": outcome,
        "response_sha256": "a" * 64,
        "provider_refusal_stage": None,
        "provider_refusal_code": None,
        "detail": None,
    }
    attempt = SimpleNamespace(**fields)
    silent = SimpleNamespace(**{**fields, "response_sha256": None})
    ledger = plain_ledger().model_copy(update={"planner_attempts": (attempt,)})
    assert edit_reply_unusable(ledger, ORIGINAL) is listed
    # The same outcome without a reply, alone or on either side of a received one.
    for chain in ((silent,), (attempt, silent), (silent, attempt)):
        mixed = ledger.model_copy(update={"planner_attempts": chain})
        assert edit_reply_unusable(mixed, ORIGINAL) is False
    attempt.provider_refusal_code = "refused"
    assert edit_reply_unusable(ledger, ORIGINAL) is False


@pytest.mark.parametrize("outcome", list(PlannerAttemptOutcome))
def test_a_fresh_call_without_a_reply_leaves_the_unusable_reply_before_it(
    outcome: PlannerAttemptOutcome,
) -> None:
    first = attempt_of(
        HAIKU, outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE, response_sha256="a" * 64
    )
    silent = attempt_of(HAIKU, outcome=PlannerAttemptOutcome.RATE_LIMITED).model_copy(
        update={"outcome": outcome}
    )
    fresh = silent.model_copy(update={"attempt": PlannerAttemptKind.FRESH})
    ledger = plain_ledger(first)

    def unusable(*attempts: Any) -> bool:
        return edit_reply_unusable(
            ledger.model_copy(update={"planner_attempts": attempts}), ORIGINAL
        )

    # A safety block is the provider's answer to the request, and a parsed outcome needs its reply.
    assert unusable(first, fresh) is (
        outcome
        in {
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerAttemptOutcome.PROVIDER_FAILURE,
            PlannerAttemptOutcome.RATE_LIMITED,
            PlannerAttemptOutcome.DEADLINE_EXCEEDED,
        }
    )
    # Any other kind of call without a reply keeps the stop, before or beside a fresh one.
    assert not unusable(silent, fresh) and not unusable(first, silent)
    repair = silent.model_copy(update={"attempt": PlannerAttemptKind.REPAIR})
    assert not unusable(first, repair)


def test_an_unusable_reply_needs_an_attempt_on_this_prompt_and_no_question() -> None:
    attempt = attempt_of(
        EXTERNAL, outcome=PlannerAttemptOutcome.SCHEMA_FAILURE, response_sha256="a" * 64
    )
    ledger = plain_ledger(attempt)
    assert edit_reply_unusable(ledger, ORIGINAL)
    assert not edit_reply_unusable(plain_ledger(), ORIGINAL)
    for change in (
        {"original_prompt_sha256": "0" * 64},
        {"original_prompt_id": "another-prompt"},
        {"edit_job": "edit-v1"},
        {"clarification": SimpleNamespace(usable=False)},
        {"status": LedgerStatus.COMPLETE},
        {"coverage_verdict": CoverageVerdict.TRUSTED},
        {"planner_attempts": (attempt,) * 9},
    ):
        assert not edit_reply_unusable(ledger.model_copy(update=change), ORIGINAL), change


def test_a_stored_plan_with_a_cut_off_planner_call_is_not_an_unusable_reply() -> None:
    """The check a resumed job repeats: every attempt has its reply, one call left no attempt."""

    attempt = attempt_of(
        EXTERNAL, outcome=PlannerAttemptOutcome.SCHEMA_FAILURE, response_sha256="a" * 64
    )
    ledger = plain_ledger(attempt)
    assert edit_reply_unusable(ledger, ORIGINAL)
    cut_off = LedgerDiagnostic(code=DEADLINE_DIAGNOSTIC, message="Synthetic deadline")
    for diagnostics in ((cut_off,), (*ledger.diagnostics, cut_off)):
        stored = ledger.model_copy(update={"diagnostics": diagnostics})
        assert not edit_reply_unusable(stored, ORIGINAL)


# Admission: the client's own image limits, with the encoded mask.


def encoded_mask() -> bytes:
    return encode_route_mask(MASK, encoding="openai_alpha", width=WIDTH, height=HEIGHT)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_total_input_bytes", len(SOURCE) + len(encoded_mask())),
        ("max_input_image_bytes", max(len(SOURCE), len(MASK), len(encoded_mask()))),
        ("max_input_pixels", WIDTH * HEIGHT),
    ],
)
async def test_a_source_and_mask_over_a_client_limit_are_refused_at_admission(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: int
) -> None:
    """At the limit and one below it, for a job without any reference image."""

    for limit, fits in ((value, True), (value - 1, False)):
        root = project_tmp / str(limit)
        root.mkdir()
        rig = Rig(root, monkeypatch)
        rig.executor._config = rig.executor._config.model_copy(update={field: limit})
        rig.planning(JOB_ID)
        settled = rig.settle(JOB_ID)
        if fits:
            assert settled.state is State.CANDIDATE_QUEUED
        else:
            assert pd.REFUSED_REFERENCES_UNFIT in kept(rig)
        await rig.runtime.close()


# The closed list of the new trigger, as a property.


CODES = st.sampled_from(
    [
        STOP,
        DEPENDENT,
        *sorted(pd.GENERATION_STOP_DETAILS),
        "observation_semantic_conflict",
        "planner_incomplete",
        STOP.upper(),
        f" {STOP}",
        "",
    ]
)


# Half of the lists start with the trigger, so its details are really exercised.
STOPS = st.lists(CODES, max_size=3).map(tuple)
LED = STOPS.map(lambda codes: (STOP, *codes))


@given(codes=st.one_of(LED, STOPS), key=st.booleans(), leg=st.booleans())
def test_property_the_new_trigger_is_an_allowlist(
    codes: tuple[str, ...], key: bool, leg: bool
) -> None:
    def trigger(unobserved: bool) -> str | None:
        return pd.unplanned_trigger(
            codes,
            open_questions_without_edits=False,
            generation_stops=leg,
            unobserved_stop=unobserved,
        )

    allowed = (
        key
        and codes[:1] == (STOP,)
        and len(set(codes)) == len(codes)
        and set(codes[1:]) <= pd.GENERATION_STOP_DETAILS | {DEPENDENT}
    )
    assert (trigger(key) == STOP) is allowed
    if not allowed:
        # The key changes nothing about any other stop.
        assert trigger(key) == trigger(False)


@pytest.mark.parametrize("flag", [1, "true", None])
def test_the_new_trigger_flag_must_be_a_boolean(flag: Any) -> None:
    assert (
        pd.unplanned_trigger((STOP,), open_questions_without_edits=False, unobserved_stop=flag)
        is None
    )
