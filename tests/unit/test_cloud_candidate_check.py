"""Route-owned checks over real scratch ledgers and SDK doubles (decisions 672/673)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_REFERENCE_VERIFY_ROLE,
)
from image_correction.config import RuntimeSettings
from image_correction.contracts import CorrectionPolicy
from image_correction.gemini_merged_primary import (
    EDIT_PLANNER_CALL_PREFIX,
    EDIT_PLANNER_STAGE,
    GEMINI_ARM_WINDOW_EXHAUSTED,
    GEMINI_SETUP_REFUSED,
    GeminiMergedPrimary,
)
from image_correction.merged_vlm_edit import MergedEditPlanner
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE, EQUIVALENCE_STAGE
from image_correction.merged_vlm_service import (
    MergedCheckContext,
    MergedEscalationError,
    MergedVlmService,
)
from image_correction.prompts import PromptFormat
from image_correction.requirement_planner import PlannerBusyError, RequirementPlanningInvocation
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import FakeClient, client, message, unrestricted_usd
from tests.unit.edit_model_check_support import ScriptedJudge, plan_for
from tests.unit.gemini_edit_rig import EditRig, Responder, edit_digest, make_edit_rig, request_text
from tests.unit.gemini_vlm_fixtures import MODEL
from tests.unit.merged_vlm_escalation_doubles import reply_for_payload
from tests.unit.merged_vlm_service_doubles import (
    LEAK_SPAN,
    TARGET,
    TextCall,
    TransportDouble,
    fast_planning,
    natural,
    settings,
)
from tests.unit.test_claude_arm_config import (
    arm_block,
    compose,
    escalation,
    overlaid,
    primary_check_profile,
)
from tests.unit.test_claude_arm_ledger import reserve, settle
from tests.unit.test_claude_arm_route import window_rows
from tests.unit.test_claude_merged_escalation import rows
from tests.unit.test_edit_model_check import PHO, extraction
from tests.unit.test_gemini_edit_planner import png_image
from tests.unit.test_gemini_vlm_provider import SCHEMA, response

pytestmark = pytest.mark.usefixtures("no_network")
JOB = "booked-edit"
OWNER = "edit-owner"
CHECK_BOUND = 294_912
EVENT_TIMEOUT = 30.0


def route_for(
    rig: EditRig, *, followups: Any = None, bound: int = CHECK_BOUND
) -> GeminiMergedPrimary:
    return GeminiMergedPrimary(
        rig.provider(EDIT_PLANNER_STAGE, EDIT_PLANNER_CALL_PREFIX),
        repair_attempts=0,
        followup_stages=followups,
        max_check_input_bytes=bound,
    )


def cloud_service(
    route: ClaudeMergedPrimary | GeminiMergedPrimary,
    *,
    attesters: tuple[str, ...] = ("gemini",),
    independence: Any = "trust_all",
    concurrent: int = 2,
    queue: int = 0,
) -> tuple[MergedVlmService, TransportDouble]:
    local = TransportDouble()
    service = MergedVlmService(
        transport=local,
        settings=settings(
            candidate_check="structured_then_vlm",
            local_attempts=None,
            local_timeout_seconds=None,
            escalation_timeout_seconds=10.0,
            edit_check_timeout_seconds=30.0,
        ),
        planning=fast_planning(max_concurrent_requests=concurrent, max_queue_depth=queue),
        escalation=route,
        order_check=None,
        attesting_providers=attesters,
        independence_scope=independence,
    )
    return service, local


def edit_rig(root: Path, *, wrong_model: bool = False, **limits: Any) -> EditRig:
    judge = ScriptedJudge()

    def answer(kwargs: dict[str, Any]) -> Any:
        assert rig.rows()[-1][1] == "dispatch_started"
        text = request_text(kwargs)
        data = json.loads(text)
        if "concepts" in data:
            payload = json.loads(reply_for_payload(data, {}, prompt=PHO.rewrite))
            payload["plan"] = plan_for(PHO.plan, text=PHO.original)
            return response(json.dumps(payload))
        if "original_requirements" in data:
            return response(judge(TextCall("", text, {}, OWNER, EQUIVALENCE_STAGE)))
        return response(extraction(PHO), model_version="wrong-model" if wrong_model else MODEL)

    rig = make_edit_rig(root, Responder(answer), digests=(natural(PHO.original).sha256,), **limits)
    return rig


async def check_edit(service: MergedVlmService) -> Any:
    step = MergedEditPlanner(
        service=service,
        target=TARGET,
        leak_min_span_bytes=LEAK_SPAN,
        candidate_check="structured_then_vlm",
    )
    plan = await step.plan(
        RequirementPlanningInvocation(
            request_id=OWNER,
            original_prompt=natural(PHO.original),
            allow_cloud=True,
            source_image=png_image(),
            escalation_job_id=JOB,
            edit_instruction=False,
        )
    )
    assert plan.outcome.failure is None, plan.outcome.failure
    ledger = plan.planning.ledger
    pending = step.rewrite(
        plan,
        ledger,
        original_text=PHO.original,
        original_format=PromptFormat.NATURAL_LANGUAGE,
        policy=CorrectionPolicy(preservation_mode="pixel_exact", max_extra_vlm_calls=0),
    )
    assert pending.pending is not None, pending.evidence.reason
    return await step.check_rewrite(pending, ledger, job_id=OWNER)


class ClaudeEditCheckDouble(FakeClient):
    """Scripted Claude planner, extractor and equivalence judge for the registered edit."""

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        text = kwargs["messages"][0]["content"][-1]["text"]
        data = json.loads(text)
        if "concepts" in data:
            payload = json.loads(reply_for_payload(data, {}, prompt=PHO.rewrite))
            payload["plan"] = plan_for(PHO.plan, text=PHO.original)
            return message(json.dumps(payload))
        if "original_requirements" in data:
            return message(ScriptedJudge()(TextCall("", text, {}, OWNER, EQUIVALENCE_STAGE)))
        return message(extraction(PHO))


@pytest.mark.parametrize(
    ("unlisted", "scope", "reason", "sends"),
    [
        pytest.param(False, None, "requirement_equivalence_judged", 2, id="listed"),
        pytest.param(True, None, "candidate_check_provider_unlisted", 0, id="unlisted"),
        pytest.param(False, "model", "candidate_check_same_model", 0, id="model"),
        pytest.param(False, "provider", "candidate_check_same_model", 0, id="provider"),
    ],
)
@pytest.mark.asyncio
async def test_haiku_overlay_candidate_check_policy(
    project_tmp: Path, unlisted: bool, scope: str | None, reason: str, sends: int
) -> None:
    raw = overlaid()
    if unlisted:
        raw["verification"]["attesting_providers"] = ["local"]
    if scope is not None:
        raw["verification"]["independence_scope"] = scope
    verification = RuntimeSettings.model_validate(raw).verification
    assert verification.provider_id == "local"

    # Test-only registration and USD allowance. The Claude adapter still admits each ledger call.
    manifest = json.dumps(
        {
            "schema": "r3-haiku-arm-manifest-v1",
            "authorizing_decision": "412",
            "jobs": [{"mode": "edit", "original_sha256": natural(PHO.original).sha256}],
        }
    ).encode()
    arm_block(raw)["job_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    budget = escalation(raw)["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    fake = ClaudeEditCheckDouble()
    runtime = compose(project_tmp, raw, manifest=manifest, fake=fake)
    try:
        assert runtime.merged_service is not None
        store = runtime.claude_call_ledger
        assert store is not None
        result = await check_edit(runtime.merged_service)

        assert (result.evidence.reason, result.evidence.check_calls) == (reason, sends)
        assert verification.attesting_providers == (("local",) if unlisted else ("local", "claude"))
        assert (result.binding is not None) == (sends == 2)
        bookings = rows(store)
        assert len(fake.calls) == len(bookings) == 1 + sends  # One planning send in every case.
        assert len({call for call, _, _ in bookings}) == len(bookings)
        assert [(role, state) for _, role, state in bookings] == [
            ("merged_vlm_primary", "succeeded")
        ] * len(bookings)
        assert window_rows(store) == [(call, "412") for call, _, _ in bookings]
    finally:
        runtime.close()


@pytest.mark.parametrize(
    ("attesters", "independence", "wrong_model", "reason", "sends"),
    [
        pytest.param(
            ("local",), "trust_all", False, "candidate_check_provider_unlisted", 0, id="A2"
        ),
        pytest.param(("gemini",), "model", False, "candidate_check_same_model", 0, id="A1-model"),
        pytest.param(
            ("gemini",), "provider", False, "candidate_check_same_model", 0, id="A1-provider"
        ),
        pytest.param(
            ("gemini",), "trust_all", True, "candidate_check_provider_failure", 1, id="A4"
        ),
        pytest.param(
            ("gemini",), "trust_all", False, "requirement_equivalence_judged", 2, id="A1-wire"
        ),
    ],
)
@pytest.mark.asyncio
async def test_gemini_policy_controls_check_dispatch_and_labels_same_model(
    project_tmp: Path,
    attesters: tuple[str, ...],
    independence: str,
    wrong_model: bool,
    reason: str,
    sends: int,
) -> None:
    """A1/A2/A4, B1-B3/B7/B8/B11, I1/I6, P2/P3."""
    rig = edit_rig(project_tmp, wrong_model=wrong_model)
    service, local = cloud_service(route_for(rig), attesters=attesters, independence=independence)
    result = await check_edit(service)

    assert (result.evidence.reason, result.evidence.check_calls) == (reason, sends)
    assert len(rig.calls) == len(rig.rows()) == 1 + sends
    assert rig.stages() == [EDIT_PLANNER_STAGE] * (1 + sends)
    assert local.attempts == local.text_calls == []
    assert all(
        part.inline_data is None for call in rig.calls[1:] for part in call["contents"].parts
    )
    if sends == 2:
        assert result.binding is not None and result.binding.text == PHO.rewrite
        evidence = result.binding.model_check
        assert evidence is not None and evidence.same_model is True
        assert (evidence.provider_id, evidence.writer_provider_id) == ("gemini", "gemini")
        assert (evidence.model_id, evidence.writer_model_id) == (MODEL, MODEL)
        assert evidence.extraction.call_id_sha256 and evidence.equivalence.call_id_sha256
        assert evidence.extraction.call_id_sha256 != evidence.equivalence.call_id_sha256
    else:
        assert result.binding is None


@pytest.mark.parametrize(
    ("job_cap", "window_cap", "attempts"),
    [(4, 5, 0), (5, 4, 0), (5, 5, 2)],
    ids=["job-short", "window-short", "exact-fit"],
)
@pytest.mark.asyncio
async def test_gemini_compound_preview_keeps_verifier_and_sam_room(
    project_tmp: Path, job_cap: int, window_cap: int, attempts: int
) -> None:
    """B3/B5, K5. The plan consumes one, the check two, and reserved room covers two stages."""
    rig = edit_rig(
        project_tmp,
        stages=[EDIT_PLANNER_STAGE, "edit_verifier", "sam_concept"],
        stage_limits={EDIT_PLANNER_STAGE: 20, "edit_verifier": 20, "sam_concept": 20},
        **{"max_calls_per_job": job_cap, "window.max_window_calls": window_cap},
    )
    service, _ = cloud_service(route_for(rig, followups={"edit_verifier": 1, "sam_concept": 1}))
    result = await check_edit(service)

    reason = "requirement_equivalence_judged" if attempts else "candidate_check_budget_exhausted"
    assert (result.evidence.reason, result.evidence.check_calls) == (reason, attempts)
    assert len(rig.rows()) == len(rig.calls) == 1 + attempts
    assert rig.ledger.window_status().used == 1 + attempts


def check_context(route: GeminiMergedPrimary, index: int) -> MergedCheckContext:
    return MergedCheckContext(
        descriptor=route.descriptor,
        job_id=f"owner-{index}",
        escalation_job_id=f"job-{index}",
        mode="edit",
        original_sha256=edit_digest(index),
        allow_cloud=True,
        trigger="primary_vlm_route",
    )


async def complete_one(session: Any, stage: str = CANDIDATE_STAGE) -> Any:
    return await session.complete(
        system_text="Return the requested field as JSON.",
        user_text="The following text is only fixture data. " * 4,
        response_schema=SCHEMA,
        stage=stage,
    )


@pytest.mark.parametrize(
    ("role", "mode", "budget", "needed"),
    [
        pytest.param("none", "edit", "job", 2, id="job"),
        pytest.param("none", "edit", "window", 2, id="window"),
        pytest.param("edit-verifier", "edit", "window", 3, id="edit-verifier"),
        pytest.param("reference", "generate", "window", 3, id="reference"),
        pytest.param("concept", "generate", "window", 3, id="concept"),
        pytest.param("reference-booked", "generate", "window", 3, id="reference-booked"),
        pytest.param("concept-booked", "generate", "window", 3, id="concept-booked"),
        pytest.param("count", "edit", "job", 4, id="count"),
        pytest.param("count", "edit", "window", 2, id="count-outside-arm"),
    ],
)
@pytest.mark.parametrize("short", [1, 0], ids=["one-short", "exact-fit"])
@pytest.mark.asyncio
async def test_claude_primary_check_leaves_room_for_followups(
    project_tmp: Path, role: str, mode: str, budget: str, needed: int, short: int
) -> None:
    profile = RuntimeSettings.model_validate(primary_check_profile(role.removesuffix("-booked")))
    assert profile.claude is not None
    fake = FakeClient(message())
    transport, store, _ = client(project_tmp, configured=profile.claude, fake=fake)
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    arm = controller.arm_admission()
    digest = natural(PHO.original).sha256
    route = ClaudeMergedPrimary(
        controller,
        ArmJobManifest(arm.authorizing_decision, "0" * 64, frozenset({(mode, digest)})),
        check_followups=profile.merged_claude_check_followups,
    )
    service, local = cloud_service(route, attesters=("claude",))
    context = MergedCheckContext(
        route.descriptor, OWNER, JOB, mode, digest, True, "primary_vlm_route"
    )
    for index in range(10 - needed + short):
        settle(
            store,
            reserve(
                store,
                index,
                arm,
                budget=profile.claude.escalation.budget,
                job=JOB if budget == "job" else None,
            ),
            "succeeded",
        )
    if role.endswith("-booked"):
        booked_role = (
            CLAUDE_REFERENCE_VERIFY_ROLE
            if role == "reference-booked"
            else CLAUDE_CONCEPT_SELECT_ROLE
        )
        for index in range(2):
            call_id = f"test-booked-followup-{index}"
            slot = store.reserve_escalation(
                call_id,
                hashlib.sha256(call_id.encode()).hexdigest(),
                booked_role,
                JOB,
                profile.claude.escalation.budget,
                transport.max_priced_call(),
                arm=arm,
            )
            settle(store, slot, "succeeded")

    calls = 2 if mode == "edit" else 1

    async def check() -> None:
        async with service.candidate_session(
            job_id=OWNER, context=context, timeout_seconds=30.0, calls=calls
        ) as session:
            await complete_one(session)
            if calls == 2:
                await complete_one(session, EQUIVALENCE_STAGE)

    if short:
        with pytest.raises(MergedEscalationError, match="candidate_check_budget_exhausted"):
            await check()
        assert fake.calls == []
    else:
        await check()
        assert len(fake.calls) == calls
    assert local.text_calls == []


@pytest.mark.asyncio
async def test_gemini_text_bound_override_refuses_before_reservation(project_tmp: Path) -> None:
    """K1/P3. The same UTF-8 request fits the larger configured bound."""
    rig = make_edit_rig(project_tmp)
    lower = route_for(rig, bound=150)
    higher = route_for(rig, bound=1024)
    arguments = {
        "system_text": "Read this text and return JSON.",
        "user_text": "á" * 90,
        "response_schema": SCHEMA,
        "prompt_revision": "fixture-rewrite",
        "job_id": JOB,
        "owner_run_id": OWNER,
        "trigger": "primary_vlm_route",
        "stage": CANDIDATE_STAGE,
        "deadline": asyncio.get_running_loop().time() + EVENT_TIMEOUT,
    }
    assert lower.admits(mode="edit", original_sha256=edit_digest(0))
    with pytest.raises(MergedEscalationError) as refused:
        await lower.complete_text(**arguments)
    assert (refused.value.code, refused.value.sent) == (GEMINI_SETUP_REFUSED, False)
    assert rig.rows() == rig.calls == rig.builds == []
    assert (await higher.complete_text(**arguments)).model_id == MODEL
    assert len(rig.rows()) == len(rig.calls) == 1


@pytest.mark.asyncio
async def test_gemini_cloud_check_overlap_cancellation_and_slot_reuse(project_tmp: Path) -> None:
    """C3/C4/C6. Two cloud calls overlap beside a held local slot and release on every exit."""
    both = asyncio.Event()
    release = asyncio.Event()
    entered = 0

    async def answer() -> Any:
        nonlocal entered
        entered += 1
        if entered == 2:
            both.set()
        await release.wait()
        return response()

    rig = make_edit_rig(project_tmp, answer)
    route = route_for(rig, bound=1024)
    service, local = cloud_service(route)

    async def run(index: int) -> Any:
        context = check_context(route, index)
        async with service.candidate_session(
            job_id=context.job_id, context=context, timeout_seconds=EVENT_TIMEOUT, calls=1
        ) as session:
            return await complete_one(session)

    async with service.text_session(job_id="local-fixture", timeout_seconds=EVENT_TIMEOUT):
        tasks = [asyncio.create_task(run(index)) for index in range(2)]
        try:
            await asyncio.wait_for(both.wait(), EVENT_TIMEOUT)
            with pytest.raises(PlannerBusyError):
                await run(2)
            tasks[0].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[0]
            release.set()
            await tasks[1]
            await run(2)
        finally:
            release.set()
            await asyncio.gather(*tasks, return_exceptions=True)

    assert sorted(state for _, state, _ in rig.rows()) == ["ambiguous", "succeeded", "succeeded"]
    assert len(rig.calls) == 3
    assert all(client.closed == ["aio", "sync"] for client in rig.clients)
    assert local.attempts == local.text_calls == []


@pytest.mark.asyncio
async def test_concurrent_gemini_checks_cannot_overspend_after_both_previews(
    project_tmp: Path,
) -> None:
    """B6. A lost reservation race refuses the second send and retains the first one."""
    rig = make_edit_rig(project_tmp, jobs=2, **{"window.max_window_calls": 3})
    route = route_for(rig, bound=1024)
    service, _ = cloud_service(route)
    after_preview = asyncio.Barrier(2)
    after_extraction = asyncio.Barrier(2)

    async def run(index: int) -> tuple[int, str | None]:
        context = check_context(route, index)
        async with service.candidate_session(
            job_id=context.job_id, context=context, timeout_seconds=EVENT_TIMEOUT, calls=2
        ) as session:
            await after_preview.wait()
            await complete_one(session)
            await after_extraction.wait()
            try:
                await complete_one(session, EQUIVALENCE_STAGE)
            except MergedEscalationError as refused:
                return session.sent, refused.code
            return session.sent, None

    async with asyncio.timeout(EVENT_TIMEOUT):
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(index)) for index in range(2)]

    assert {task.result() for task in tasks} == {(2, None), (1, GEMINI_ARM_WINDOW_EXHAUSTED)}
    assert len(rig.rows()) == len(rig.calls) == 3


@pytest.mark.asyncio
async def test_gemini_check_session_refuses_wrong_mode_digest_or_permission(
    project_tmp: Path,
) -> None:
    """B4/B9. The original job's grant is rechecked before accessing the SDK or ledger."""
    rig = make_edit_rig(project_tmp)
    route = route_for(rig)
    service, _ = cloud_service(route)
    context = check_context(route, 0)
    for update in ({"mode": "generate"}, {"original_sha256": "f" * 64}, {"allow_cloud": False}):
        with pytest.raises(MergedEscalationError, match="candidate_check_setup_refused"):
            async with service.candidate_session(
                job_id=context.job_id,
                context=replace(context, **update),
                timeout_seconds=EVENT_TIMEOUT,
                calls=1,
            ):
                pytest.fail("a foreign job grant opened a text session")
    assert rig.calls == rig.rows() == rig.builds == []
