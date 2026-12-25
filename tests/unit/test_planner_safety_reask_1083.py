"""Decision 1083: a planner call the provider's safety filter refused, and the binding repair text.

Fail-closed invariant under test: after a safety block the same request is asked again at most
``claude.roles.planner_primary.max_fresh_attempts_after_safety_block`` times, and a request that
then has no usable plan stops with ``planner_safety_blocked``; no editor or generator call and no
delivered image follows. The generation path's end states are in ``test_planner_fresh_end_states``.
Labelled doubles only (planner provider, Claude transport, auditor, editor); no live inference.
"""

from __future__ import annotations

import asyncio
import shutil
import unicodedata
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import example, given
from hypothesis import strategies as st
from path_b_rig import HEIGHT, MASK, PROMPT, SOURCE, WIDTH, Rig
from pydantic import ValidationError
from test_automatic_mode import disposition
from test_correction_gate import ScriptedAuditor
from test_correction_runtime import gate_invocation, request

from image_correction import best_effort_edit, planning_dispatch
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_settings import ClaudeSettings
from image_correction.config import (
    RuntimeSettings,
    resolve_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.contracts import ImageSize
from image_correction.correction_gate import RequirementAuditCoordinator
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    PlannerIssue,
)
from image_correction.requirement_planner import (
    PLANNER_SAFETY_BLOCKED,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    _feedback_text,
    safety_block_stands,
)
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from tests.support.vlm_backend_profiles import with_claude_planner
from tests.unit.claude_fixtures import (
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    client,
    message,
    paths,
    profile,
)
from tests.unit.test_claude_roles import without_partial_results
from tests.unit.test_planner_fresh_attempts import (
    CUPS,
    FRESH,
    KEY,
    NORMAL,
    REPAIR,
    SAFETY_KEY,
    Case,
    LabelledClaudeDouble,
    captured_reply,
    cups,
    haiku_profile,
    load_with,
    plan_args,
    repaired_reply,
    run_case,
    service,
    skipped_reply,
    text,
)
from tests.unit.test_requirement_planner import ScriptedProvider
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

ROOT = Path(__file__).resolve().parents[2]
Outcome = PlannerAttemptOutcome
USABLE, UNUSABLE = text(repaired_reply()), text(skipped_reply())


def block() -> PlannerProviderError:
    return PlannerProviderError(Outcome.SAFETY_BLOCKED)


def stands(result: Any) -> tuple[bool, bool]:
    """The two consumers' view of one result: the correction gate, then generation."""

    return tuple(  # type: ignore[return-value]
        safety_block_stands(result.ledger, trusted_plan_required=strict) for strict in (True, False)
    )


# --- how often the same request is asked again ----------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("blocks", range(4))
@pytest.mark.parametrize("safety", range(3))
async def test_a_blocked_request_is_asked_again_exactly_as_configured(
    safety: int, blocks: int
) -> None:
    provider = LabelledClaudeDouble([*(block() for _ in range(blocks)), USABLE])
    result = await service(provider, fresh=0, repair=1, safety=safety).plan(plan_args())
    made = min(blocks, safety) + 1
    assert provider.calls == [NORMAL, *[FRESH] * (made - 1)]
    assert provider.ordinals == list(range(made))
    assert [item.attempt for item in result.ledger.planner_attempts] == provider.calls
    planned = blocks <= safety
    assert (result.decision is PlannerServiceDecision.COMPLETE) is planned
    assert stands(result) == (not planned, not planned)


@pytest.mark.asyncio
@pytest.mark.parametrize("form", ["NFC", "NFD"])
async def test_a_re_ask_sends_the_same_bytes_under_another_ordinal(form: Any) -> None:
    raw = unicodedata.normalize(form, "Không vẽ mũ; exactly 2 red cups (Кот) “Sale”.")
    args = plan_args()
    args = args.model_copy(
        update={
            "original_prompt": build_prompt_envelope(
                prompt_id="original_prompt",
                role=PromptRole.ORIGINAL,
                raw_content=raw,
                declared_format=PromptFormat.NATURAL_LANGUAGE,
            )
        }
    )
    provider = LabelledClaudeDouble([block(), block(), block()])
    await service(provider, fresh=0, safety=2).plan(args)
    assert len(provider.prompts) == 3
    assert {(item.system_text, item.user_text, item.sha256) for item in provider.prompts} == {
        (provider.prompts[0].system_text, provider.prompts[0].user_text, provider.prompts[0].sha256)
    }
    assert [item.fresh_ordinal for item in provider.prompts] == [0, 1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("script", "fresh", "safety", "calls", "planned"),
    [
        # A later reply without a plan does not lift the block.
        ([block(), UNUSABLE], 0, 1, [NORMAL, FRESH], False),
        # Each count pays only for its own cause.
        ([block(), UNUSABLE, USABLE], 0, 2, [NORMAL, FRESH], False),
        ([UNUSABLE, block(), USABLE], 2, 0, [NORMAL, FRESH], False),
        ([block(), UNUSABLE, USABLE], 1, 1, [NORMAL, FRESH, FRESH], True),
        ([UNUSABLE, block(), USABLE], 1, 1, [NORMAL, FRESH, FRESH], True),
        ([text(captured_reply()), block(), USABLE], 0, 1, [NORMAL, REPAIR, FRESH], True),
        ([text(captured_reply()), block(), block()], 0, 1, [NORMAL, REPAIR, FRESH], False),
        # A call that got no answer for another reason ends the sequence.
        ([block(), PlannerProviderError(Outcome.RATE_LIMITED)], 0, 2, [NORMAL, FRESH], False),
        ([block(), PlannerProviderError(Outcome.DEADLINE_EXCEEDED)], 0, 2, [NORMAL, FRESH], False),
    ],
)
async def test_the_two_counts_are_spent_apart(
    script: list[Any], fresh: int, safety: int, calls: list[Any], planned: bool
) -> None:
    provider = LabelledClaudeDouble(list(script))
    result = await service(provider, fresh=fresh, safety=safety).plan(plan_args())
    assert provider.calls == calls
    assert (result.decision is PlannerServiceDecision.COMPLETE) is planned
    assert stands(result) == (not planned, not planned)


def scripted(name: str) -> Any:
    """The labelled provider answer of one step of the property below."""

    if name == "usable":
        return cups()
    if name == "conflict":
        return cups(selector=True)
    if name == "not json":
        return name
    return PlannerProviderError(
        Outcome.SAFETY_BLOCKED
        if name == "blocked"
        else Outcome.RATE_LIMITED
        if name == "limited"
        else Outcome.DEADLINE_EXCEEDED
    )


@given(
    steps=st.lists(
        st.sampled_from(["usable", "conflict", "not json", "blocked", "limited", "late"]),
        min_size=6,
        max_size=6,
    ),
    # The planner holds at most four calls in all.
    counts=st.sampled_from([(f, s) for f in range(4) for s in range(4 - f)]),
)
@example(steps=["blocked"] * 6, counts=(1, 2))
@example(steps=["conflict", "blocked"] * 3, counts=(2, 1))
def test_property_each_cause_has_its_own_bound_and_a_block_never_ends_in_nothing(
    steps: list[str], counts: tuple[int, int]
) -> None:
    fresh, safety = counts
    script = [scripted(name) for name in steps]
    case = Case(CUPS, False, (), {}, repair=0, wire="v15")
    result, provider = asyncio.run(run_case(case, *script, fresh=fresh, safety=safety))
    # The oracle: walk the script, paying for each further call from the count of its cause.
    left = {"blocked": safety, "conflict": fresh, "not json": fresh}
    expected = 1
    for name in steps:
        paying = ("conflict", "not json") if name in {"conflict", "not json"} else (name,)
        if left.get(name, 0) < 1:
            break
        for item in paying:
            left[item] -= 1
        expected += 1
    assert len(provider.calls) == expected
    made = steps[:expected]
    planned = made[-1] == "usable"
    assert bool(result.ledger.requirements) is planned
    assert stands(result) == (("blocked" in made and not planned),) * 2


# --- a blocked repair beside a partial plan ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("safety", range(3))
@pytest.mark.parametrize("input_image", [True, False])
async def test_a_blocked_repair_of_a_partial_plan_is_asked_again_for_a_job_with_an_image(
    safety: int, input_image: bool
) -> None:
    case = Case(CUPS, False, (cups(atomic=False),), {}, repair=1, wire="v15")
    result, provider = await run_case(
        case, *(block() for _ in range(4)), fresh=0, safety=safety, input_image=input_image
    )
    assert provider.calls == [NORMAL, REPAIR, *[FRESH] * (safety if input_image else 0)]
    # Without a better plan the partial one is what is left, with every call on record.
    assert result.ledger.requirements
    assert [item.attempt for item in result.ledger.planner_attempts] == provider.calls
    assert stands(result) == (True, False)
    # The profile's projection already holds the longest of these chains.
    loaded = load_with(0, safety=safety)
    assert loaded.claude is not None
    assert len(provider.calls) <= loaded.claude.roles.planner_primary.calls_per_job


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "repaired"),
    [
        # A question is never asked away, with or without a plan beside it.
        ("question", "blocked"),
        ("question beside a partial plan", "blocked"),
        # Beside a partial plan only a block is asked again; the other count stays unspent too.
        ("partial", "not json"),
        ("partial", "limited"),
    ],
)
async def test_no_other_ledger_or_repair_outcome_spends_the_safety_count(
    first: str, repaired: str
) -> None:
    body = cups(atomic=False) if "partial" in first else cups("bowl")
    if "question" in first:
        body["clarification"] = {"interpretation": "none", "question": "Which one?"}
    case = Case(CUPS, True, (body,), {}, repair=1, wire="v15")
    result, provider = await run_case(case, scripted(repaired), cups(), fresh=1, safety=1)
    assert provider.calls == [NORMAL, REPAIR]
    assert (result.ledger.clarification is not None) is ("question" in first)
    assert bool(result.ledger.requirements) is ("partial" in first)
    # An input image needs a trusted plan, so a block beside either of them stands.
    assert stands(result)[0] is (repaired == "blocked")


@given(
    steps=st.lists(
        st.sampled_from(["usable", "partial", "unbound", "not json", "blocked", "limited"]),
        min_size=5,
        max_size=5,
    ),
    # Repair, fresh and safety counts; the planner holds at most four calls in all.
    counts=st.sampled_from(
        [(r, f, s) for r in range(2) for f in range(4 - r) for s in range(4 - r - f)]
    ),
    input_image=st.booleans(),
)
@example(steps=["partial", *["blocked"] * 4], counts=(1, 0, 2), input_image=True)
@example(steps=["partial", *["blocked"] * 4], counts=(1, 0, 2), input_image=False)
def test_property_the_chain_keeps_its_projection_and_only_a_trusted_plan_lifts_a_block(
    steps: list[str], counts: tuple[int, int, int], input_image: bool
) -> None:
    repair, fresh, safety = counts
    bodies = {"partial": cups(atomic=False), "unbound": cups("bowl")}
    case = Case(CUPS, False, (), {}, repair=repair, wire="v15")
    result, provider = asyncio.run(
        run_case(
            case,
            *(bodies.get(name) or scripted(name) for name in steps),
            fresh=fresh,
            safety=safety,
            input_image=input_image,
        )
    )
    made = steps[: len(provider.calls)]
    assert len(made) <= 1 + repair + fresh + safety
    paid = [before for before, kind in zip(made, provider.calls[1:], strict=False) if kind is FRESH]
    assert paid.count("blocked") <= safety and len(paid) - paid.count("blocked") <= fresh
    trusted = result.decision is PlannerServiceDecision.COMPLETE
    assert stands(result)[0] is ("blocked" in made and not trusted)
    # A usable reply always ends the chain, and nothing else is a trusted plan.
    assert trusted is (made[-1] == "usable")


# --- cancellation, concurrency and the call ledger --------------------------------------------


class HeldDouble(LabelledClaudeDouble):
    """Labelled double whose re-ask waits until the job is cancelled."""

    def __init__(self) -> None:
        super().__init__([block()] * 4)
        self.held = asyncio.Event()

    async def complete(self, **kwargs: Any) -> Any:
        if kwargs["attempt"] is FRESH:
            self.calls.append(FRESH)
            self.held.set()
            await asyncio.Event().wait()
        return await super().complete(**kwargs)


@pytest.mark.asyncio
async def test_a_cancelled_re_ask_is_the_last_call() -> None:
    provider = HeldDouble()
    planner = service(provider, fresh=0, safety=2)
    task = asyncio.create_task(planner.plan(plan_args()))
    await asyncio.wait_for(provider.held.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert provider.calls == [NORMAL, FRESH]
    assert planner.snapshot().active == 0


@pytest.mark.asyncio
async def test_two_jobs_at_once_never_share_a_count() -> None:
    provider = LabelledClaudeDouble([block()] * 8)
    planner = service(provider, fresh=0, safety=1)
    jobs = [
        plan_args().model_copy(update={"request_id": name}) for name in ("planner-1", "planner-2")
    ]
    results = await asyncio.gather(*(planner.plan(item) for item in jobs))
    assert sorted(provider.ordinals) == [0, 0, 1, 1]
    assert all(len(item.ledger.planner_attempts) == 2 and all(stands(item)) for item in results)


class _Messages(FakeClient):
    """Labelled transport double: one scripted provider message per request."""

    def __init__(self, *replies: Any) -> None:
        super().__init__()
        self._replies = iter(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.reply = next(self._replies)
        return await super().create(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [None, 1])
async def test_the_claude_provider_books_the_re_ask_as_its_own_call(
    project_tmp: Path, limit: int | None
) -> None:
    """Only the new key is on. A window with one call left refuses the re-ask before sending."""

    raw = profile()
    raw["roles"]["planner_primary"].update(repair_attempts=1, **{KEY: 0, SAFETY_KEY: 1})
    if limit is not None:
        raw["ledger"]["role_limits"]["planner"] = limit
    fake = _Messages(message("", stop="refusal"), message(USABLE))
    transport, store, _ = client(
        project_tmp, fake=fake, configured=ClaudeSettings.model_validate(raw)
    )
    planner = service(ClaudeRequirementPlannerProvider(transport), fresh=0, safety=1)
    result = await planner.plan(plan_args())
    sent = 2 if limit is None else 1
    assert len(fake.calls) == store.counts()["consumed_or_held"] == sent
    first, last = result.ledger.planner_attempts
    assert (first.outcome, last.attempt) == (Outcome.SAFETY_BLOCKED, FRESH)
    assert last.outcome is (Outcome.SUCCEEDED if limit is None else Outcome.RATE_LIMITED)
    # The provider's refusal still stands when the call ledger refused the re-ask.
    assert stands(result) == ((limit is not None),) * 2


# --- the correction API path --------------------------------------------------------------------

ALL_KEYS = tuple(
    name.rpartition(".")[2]
    for name in (
        planning_dispatch.KEY_UNPLANNED_FROM_GENERATION,
        planning_dispatch.KEY_IMPLIED_WHOLE_IMAGE_SCOPE,
        planning_dispatch.KEY_AFTER_UNPLANNED_VIOLATION,
        planning_dispatch.KEY_AFTER_UNOBSERVED_TARGET,
        planning_dispatch.KEY_CARRY_UNSENT_INPUTS,
        planning_dispatch.KEY_AFTER_UNUSABLE_PLANNER_REPLY,
    )
)


async def api_job(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: list[Any],
    *,
    safety: int,
    automatic: bool = True,
    planner: Any = None,
) -> tuple[Any, Any, Rig, LabelledClaudeDouble, ScriptedAuditor]:
    """Plan one edit through the real gate and runtime with every plan-less route on."""

    rig = Rig(
        project_tmp,
        monkeypatch,
        generation_keys=ALL_KEYS,
        settings={
            "best_effort_edit": True,
            "review_mode": (
                CandidateReviewMode.AUTOMATIC if automatic else CandidateReviewMode.ALWAYS_REVIEW
            ),
        },
    )
    rig.runtime._settings = replace(rig.runtime._settings, allow_cloud=True)
    provider = LabelledClaudeDouble(script)
    auditor = ScriptedAuditor(mode="no_op")
    rig.runtime._requirements = replace(
        rig.runtime._requirements,
        coordinator=RequirementAuditCoordinator(
            planner=planner or service(provider, fresh=0, safety=safety), auditor=auditor
        ),
    )
    base = request(SOURCE)
    correction_request = base.model_copy(
        update={
            "original_prompt": PROMPT,
            "edit_job": "edit-v1",
            "source_size": ImageSize(width=WIDTH, height=HEIGHT),
            "policy": base.policy.model_copy(update={"allow_cloud": True}),
        }
    )
    submission = rig.runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=SOURCE,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-1083",
        evaluated_at=datetime.now(UTC),
        user_mask=MASK if automatic else None,
    )
    # The shared builder describes an 8x8 job; this one has the rig's picture.
    invocation = gate_invocation(project_tmp, base, SOURCE)
    shown, planned = invocation.audit.source_image, invocation.planning.source_image
    assert planned is not None
    size = {"width": WIDTH, "height": HEIGHT}
    planning = invocation.planning.model_copy(
        update={
            "allow_cloud": True,
            "source_image": planned.model_copy(update=size),
            "edit_instruction": True,
            "original_prompt": build_prompt_envelope(
                prompt_id="original-prompt",
                role=PromptRole.ORIGINAL,
                raw_content=PROMPT,
                declared_format=PromptFormat.NATURAL_LANGUAGE,
            ),
        }
    )
    job, outcome = await rig.runtime.execute_planning(
        submission,
        replace(
            invocation,
            request=correction_request,
            planning=planning,
            audit=replace(
                invocation.audit,
                request=correction_request,
                source_image=replace(shown, manifest=replace(shown.manifest, **size)),
            ),
        ),
    )
    return job, outcome, rig, provider, auditor


@pytest.mark.asyncio
@pytest.mark.parametrize("last", ["blocked", "unusable"])
@pytest.mark.parametrize("safety", [0, 1])
async def test_a_blocked_api_edit_stops_before_every_plan_less_route(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, safety: int, last: str
) -> None:
    script = [block(), block() if last == "blocked" else "not json"]
    job, outcome, rig, provider, auditor = await api_job(
        project_tmp, monkeypatch, script, safety=safety
    )
    assert provider.calls == [NORMAL, *[FRESH] * safety]
    assert outcome.reason_codes == (PLANNER_SAFETY_BLOCKED,)
    assert (job.state, job.reason_code) == (CorrectionJobState.FAILED, PLANNER_SAFETY_BLOCKED)
    record = disposition(rig.store, job.job_id)
    assert record["gate_id"] == "G01"
    assert record["reason_codes"] == [PLANNER_SAFETY_BLOCKED]
    # No editor call, no image and no audit of a request the provider refused.
    assert rig.editor.calls == [] and auditor.calls == 0
    kinds = {item.kind for item in rig.store.artifacts_for_job(job.job_id)}
    assert not kinds & {
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
        CorrectionArtifactKind.VISUAL_REPORT,
    }


@pytest.mark.asyncio
async def test_the_same_api_edit_without_a_block_still_takes_the_plan_less_route(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the test above: only the block closes the route."""

    job, outcome, _, provider, _ = await api_job(project_tmp, monkeypatch, ["not json"], safety=1)
    assert provider.calls == [NORMAL]
    assert outcome.reason_codes == ("planner_incomplete",)
    assert job.state is CorrectionJobState.CANDIDATE_QUEUED


@pytest.mark.asyncio
@pytest.mark.parametrize("repair_blocked", [True, False])
async def test_a_partial_plan_beside_a_block_stops_the_api_edit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, repair_blocked: bool
) -> None:
    """Generation goes on from a partial plan. The correction gate needs a trusted one."""

    partial = cups(atomic=False)
    case = Case(CUPS, True, (partial,), {}, repair=1, wire="v15")
    result, provider = await run_case(case, block() if repair_blocked else partial, fresh=0)
    assert provider.calls == [NORMAL, REPAIR]
    assert result.ledger.requirements
    assert stands(result) == (repair_blocked, False)

    async def settled(_invocation: Any) -> Any:
        """Labelled double: the result the real planner service settled above."""
        return result

    planner = service(LabelledClaudeDouble([]), fresh=0)
    monkeypatch.setattr(planner, "plan", settled)
    job, outcome, rig, _, auditor = await api_job(
        project_tmp, monkeypatch, [], safety=0, planner=planner
    )
    if repair_blocked:
        assert outcome.reason_codes == (PLANNER_SAFETY_BLOCKED,)
        assert (job.state, job.reason_code) == (CorrectionJobState.FAILED, PLANNER_SAFETY_BLOCKED)
    else:
        # The control: without the block the same partial plan keeps its earlier code.
        assert outcome.reason_codes == ("planner_incomplete",)
        assert job.reason_code != PLANNER_SAFETY_BLOCKED
    assert rig.editor.calls == [] and auditor.calls == 0


@pytest.mark.asyncio
async def test_a_blocked_api_edit_under_review_names_the_block(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, outcome, rig, _, _ = await api_job(
        project_tmp, monkeypatch, [block()], safety=0, automatic=False
    )
    assert outcome.reason_codes == (PLANNER_SAFETY_BLOCKED,)
    assert (job.state, job.reason_code) == (CorrectionJobState.NEEDS_REVIEW, PLANNER_SAFETY_BLOCKED)
    assert rig.editor.calls == []


def test_a_cancelled_blocked_edit_ends_cancelled(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, settings={"best_effort_edit": True})
    job = rig.planning("cancelled-1083")
    rig.store.request_cancel(job.job_id, expected_etag=job.etag)
    assert rig.settle(job.job_id, PLANNER_SAFETY_BLOCKED).state is CorrectionJobState.CANCELLED
    assert rig.editor.calls == []


def test_the_stop_is_in_no_list_of_a_plan_less_route() -> None:
    assert PLANNER_SAFETY_BLOCKED not in planning_dispatch.UNPLANNED_TRIGGERS
    assert best_effort_edit.planning_trigger((PLANNER_SAFETY_BLOCKED,)) is None


@pytest.mark.asyncio
async def test_a_partial_plan_beside_a_block_serves_generation_but_not_the_gate() -> None:
    """The gate edits only on a trusted plan; generation goes on from a partial one as before."""

    case = Case(CUPS, False, (), {}, repair=0, wire="v15")
    result, _ = await run_case(case, block(), cups(atomic=False), fresh=0, safety=1)
    assert result.ledger.requirements
    assert stands(result) == (True, False)


# --- configuration ------------------------------------------------------------------------------


def test_the_haiku_generation_profile_re_asks_once_and_an_override_is_used() -> None:
    primary = haiku_profile()["claude"]["roles"]["planner_primary"]
    assert (primary["enabled"], primary[SAFETY_KEY]) == (True, 1)
    for safety in (0, 1, 2):
        loaded = load_with(0, safety=safety)
        assert loaded.claude is not None
        assert loaded.claude.roles.planner_primary.calls_per_job == 2 + safety
        payload = runtime_settings_identity_payload(loaded)
        row = payload["claude"]["roles"]["planner_primary"]
        # 0 keeps the identity of a profile from before the key; every other value moves it.
        assert row.get(SAFETY_KEY) == (safety or None)
        assert (SAFETY_KEY in row) is bool(safety)


def test_the_profile_refuses_re_asks_the_planner_chain_cannot_hold() -> None:
    with pytest.raises(ValidationError, match="max_attempts 4 is below the 5 attempts"):
        load_with(0, safety=3)
    with pytest.raises(ValidationError, match="max_attempts 4 is below the 5 attempts"):
        load_with(1, safety=2)
    assert load_with(1, safety=1).claude is not None


@pytest.mark.parametrize("bad", [-1, True, 1.5, "1", None])
def test_the_profile_refuses_a_malformed_re_ask_count(bad: Any) -> None:
    with pytest.raises(ValidationError, match=SAFETY_KEY):
        load_with(0, safety=bad)


def test_the_profile_refuses_a_missing_re_ask_count() -> None:
    document = haiku_profile()
    del document["claude"]["roles"]["planner_primary"][SAFETY_KEY]
    with pytest.raises(ValidationError, match="declare every setting"):
        RuntimeSettings.model_validate(document)


@pytest.mark.parametrize("bad", [-1, True, 1.0, "1", None])
def test_the_service_refuses_a_malformed_re_ask_count(bad: Any) -> None:
    with pytest.raises(ValueError, match="re-ask attempts must be a non-negative integer"):
        service(LabelledClaudeDouble([]), fresh=0, safety=bad, max_attempts=4)


def test_the_service_refuses_re_asks_that_nothing_would_run() -> None:
    local = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    with pytest.raises(ValueError, match="need a cloud primary"):
        service(local, fresh=0, repair=0, safety=1, max_attempts=2)
    provider = LabelledClaudeDouble([])
    with pytest.raises(ValueError, match="attempt cap is below"):
        service(provider, fresh=1, safety=1, max_attempts=3)
    assert service(provider, fresh=1, safety=1, max_attempts=4).max_attempts == 4


def test_the_runtime_gives_each_count_to_the_planner(tmp_path: Path) -> None:
    paths(tmp_path)
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = True
    raw["correction"] = None
    without_partial_results(raw)
    raw["claude"] = profile()
    raw["claude"]["roles"]["audit"]["enabled"] = False
    raw["claude"]["roles"]["verification"]["enabled"] = False
    raw = with_claude_planner(raw)
    raw["claude"]["roles"]["planner_primary"].update({KEY: 0, SAFETY_KEY: 2})
    runtime = requirement_audit_runtime_from_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        claude_client_factory=FakeFactory(FakeClient()),
        secret_loader=DummySecretLoader(),
    )
    try:
        planner = runtime.planner
        counts = (planner._primary_fresh_attempts, planner._primary_safety_reask_attempts)
        assert counts == (0, 2)
    finally:
        runtime.close()


EXPERIMENTS = (
    "haiku-lmf691",
    "haiku-planner-fold-check",
    "haiku-planner-lmf1",
    "haiku-planner-lmf2",
    "haiku-planner-lmf3",
    "planner-effort-ab",
    # A named-edit slot has no name for a further normal call.
    "c11-haiku-laptop-edit",
)


@pytest.mark.parametrize("name", EXPERIMENTS)
def test_a_profile_with_a_fixed_call_chain_declares_no_re_ask(name: str) -> None:
    document = yaml.safe_load(
        (ROOT / f"configs/overlays/{name}.example.yaml").read_text(encoding="utf-8")
    )
    primary = document["claude"]["roles"]["planner_primary"]
    assert primary["enabled"] is True and primary[SAFETY_KEY] == 0


# --- item 4: the repair text of an ambiguous binding ----------------------------------------------

ISSUE = PlannerIssue("binding_ambiguous", 0, "Multiple source occurrences.", item=1)


def test_the_repair_text_states_the_rule_the_matcher_applies() -> None:
    plain = _feedback_text(ISSUE, {1: "red cup"})
    contextual = _feedback_text(ISSUE, {1: "red cup"}, contextual=True)
    for found in (plain, contextual):
        assert found.startswith("segment 0, ") and ": binding_ambiguous: this " in found
        # The matcher checks every item, whatever its kind and with or without a dependency.
        assert "whatever its kind and with or without depends_on" in found
        assert "exact NFC text" in found
        assert "binding target" not in found and "than it has places" not in found
    # Only the reply format that has context fields may be told to use them.
    assert "left_context and right_context" in contextual and "context" not in plain
    assert "until it occurs once" in plain
    assert "until exactly one place matches" in contextual
    assert _feedback_text(ISSUE, {1: "red cup"}, contextual=True) == contextual


@pytest.mark.asyncio
async def test_a_repair_prompt_carries_the_text_of_its_reply_format() -> None:
    """The word "cup" occurs twice, and the row naming it has no dependency."""

    body = cups()
    body["requirements"] = [
        {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
        {"segment": 0, "kind": "entity", "excerpt": "plate", "atomic": True},
    ]
    case = Case("red cup, blue cup, plate.", False, (body,), body, wire="v15")
    result, provider = await run_case(case, body, fresh=0)
    assert provider.calls == [NORMAL, REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    repair_prompt = provider.prompts[1].user_text
    assert "binding_ambiguous: this excerpt occurs more than once" in repair_prompt
    assert "left_context" not in repair_prompt
