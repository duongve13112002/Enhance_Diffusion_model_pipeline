"""Decision 1076: how a job ends after its fresh planner call, per earlier shape and outcome.

The end state of an edit follows the fresh call's own outcome, never the shape of the attempts
before it. The Claude planner provider, its client and call ledger, the planner service, the
generation stages and the edit dispatch are the real ones. Labelled doubles: the Claude transport,
the credential, the picture generator and the editor. Nothing here is live inference.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

import anthropic
import httpx2
import pytest
from generation_leg_rig import LegRig

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeDispatchExpiredError,
    ClaudeLedgerError,
    ClaudeNamedEditSlotReservedError,
)
from image_correction.claude_capabilities import ClaudePreDispatchError, ClaudeSetupError
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_settings import ClaudeSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission
from image_correction.generation_planning import (
    PLANNER_IDENTITY_MISSING,
    PLANNER_SAFETY_BLOCKED,
    edit_reply_unusable,
    fresh_call_stop,
)
from image_correction.merged_vlm_generation import MergedGenerationStep
from image_correction.planning_dispatch import PLANNER_STOP_UNUSABLE_REPLY
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import SecretLoadError
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, client, message, profile
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TARGET,
    TransportDouble,
    fast_planning,
    service_for,
)
from tests.unit.test_generation_batch_e1_pipeline import ACTOR
from tests.unit.test_generation_original_dispatch_1050 import (
    HAIKU,
    NOT_JSON,
    ORIGINAL,
    attempt_of,
    plain_ledger,
)
from tests.unit.test_planning_dispatch_stops_1066 import (
    LEG,
    UNUSABLE,
    UNUSABLE_ON,
    selector_conflict,
    submitted,
    x03,
)

State = GenerationJobState
Outcome = PlannerAttemptOutcome
REQUEST = httpx2.Request("POST", "https://example.invalid/v1/messages")
FRESH_ID = ":fresh1"


def changed(**top: Any) -> str:
    """The reply of ``selector_conflict`` with some of its top-level fields replaced."""

    return json.dumps({**json.loads(selector_conflict()), **top})


def repairable() -> str:
    """A refused payload that one repair may fix: a row with a key the contract does not know."""

    (row,) = json.loads(selector_conflict())["requirements"]
    return changed(requirements=[{**row, "unknown_key": 1}], source_selectors=[])


class Shape(NamedTuple):
    """The replies up to the end of the repair step, the repair count and the recorded kinds."""

    replies: tuple[str, ...]
    repair: int
    kinds: tuple[str, ...]


SHAPES = {
    "conflict-repair-skipped": Shape((selector_conflict(),), 1, ("normal",)),
    "conflict-repair-not-due": Shape((selector_conflict(),), 0, ("normal",)),
    "unreadable-repair-empty": Shape((repairable(), selector_conflict()), 1, ("normal", "repair")),
    "unreadable-repair-not-due": Shape((NOT_JSON,), 1, ("normal",)),
    "unreadable-no-repair": Shape((NOT_JSON,), 0, ("normal",)),
    "unreadable-repair-unreadable": Shape((repairable(), NOT_JSON), 1, ("normal", "repair")),
}
# The shapes whose earlier replies built an empty ledger; the others left none.
EMPTY_LEDGER = tuple(name for name in SHAPES if selector_conflict() in SHAPES[name].replies)


def status_error(status: int) -> Exception:
    return anthropic.APIStatusError(
        "labelled", response=httpx2.Response(status, request=REQUEST), body=None
    )


# What the transport double answers to the fresh call, by the class of its outcome.
WITHOUT_PLAN: dict[str, Any] = {"conflict": selector_conflict(), "not-json": NOT_JSON}
NO_REPLY: dict[str, Any] = {
    "rate-limit": status_error(429),
    "outage": anthropic.APIConnectionError(request=REQUEST),
    "server-error": status_error(529),
    "deadline": TimeoutError(),
}
SPENT_BUDGET = "spent-budget"
SAFETY = "safety-block"
# Calls refused on this machine, before any request: (the error, where it is raised).
LOCAL_REFUSALS: dict[str, Exception] = {
    "credential": SecretLoadError(),
    "setup": ClaudeSetupError("labelled"),
    "call-ledger": ClaudeLedgerError(),
}
ANSWERS: dict[str, Any] = {
    **WITHOUT_PLAN,
    **NO_REPLY,
    SAFETY: message("", stop="refusal"),
}


class ScriptedClaude(FakeClient):
    """Labelled transport double: one scripted reply or transport error per request."""

    def __init__(self, steps: list[Any]) -> None:
        super().__init__()
        self.steps = deque(steps)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        step = self.steps.popleft()
        if isinstance(step, Exception):
            raise step
        return message(step) if isinstance(step, str) else step


def planner_double(
    root: Path, shape: Shape, fresh: str | None, safety: int = 0
) -> tuple[ClaudeRequirementPlannerProvider, ScriptedClaude]:
    """The real Claude provider, client and call ledger over the scripted transport."""

    raw = profile()
    raw["roles"]["planner_primary"].update(
        repair_attempts=shape.repair,
        max_fresh_attempts_after_unusable_reply=int(fresh is not None and not safety),
        max_fresh_attempts_after_safety_block=safety,
    )
    if fresh == SPENT_BUDGET:
        raw["ledger"]["role_limits"]["planner"] = len(shape.replies)
    # A call refused on this machine or by a spent budget never reaches the transport.
    unsent = fresh is None or fresh in LOCAL_REFUSALS or fresh == SPENT_BUDGET
    fake = ScriptedClaude([*shape.replies, *(() if unsent else (ANSWERS.get(fresh, fresh),))])
    secret = DummySecretLoader()
    transport, ledger, factory = client(
        root, configured=ClaudeSettings.model_validate(raw), fake=fake, secret=secret
    )
    before = len(shape.replies)
    if fresh == "credential":
        load = secret.load

        def refused_load(path: str) -> Any:
            if secret.calls >= before:
                raise LOCAL_REFUSALS["credential"]
            return load(path)

        secret.load = refused_load  # type: ignore[method-assign]
    elif fresh == "setup":

        def refused_client(**kwargs: Any) -> Any:
            if len(factory.calls) >= before:
                raise LOCAL_REFUSALS["setup"]
            return factory(**kwargs)

        transport._client_factory = refused_client  # type: ignore[assignment]
    elif fresh == "call-ledger":
        reserve = ledger.reserve

        def refused_reserve(call_id: str, *args: Any) -> Any:
            if call_id.endswith(FRESH_ID):
                raise LOCAL_REFUSALS["call-ledger"]
            return reserve(call_id, *args)

        ledger.reserve = refused_reserve  # type: ignore[method-assign]
    return ClaudeRequirementPlannerProvider(transport), fake


class End(NamedTuple):
    state: State
    reason: str
    editor_calls: int
    pictures: int
    planner_stop: str | None
    attempts: tuple[str, ...]


async def ended(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    shape: Shape,
    fresh: str | None,
    *,
    edit: bool = True,
    safety: int = 0,
) -> tuple[End, Any]:
    """Run one job to its end; ``fresh`` None is a profile with the count at 0.

    With ``safety`` the fresh call is the re-ask after a safety block, and the other count is 0.
    """

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    # Else the correction side refuses the cloud job itself, and no editor call proves nothing.
    rig.runtime._settings = replace(rig.runtime._settings, allow_cloud=True)
    provider, fake = planner_double(project_tmp / "claude", shape, fresh, safety)
    service, generator, _ = x03(project_tmp, rig, UNUSABLE_ON, provider=provider)
    planner = service._stages._planner
    planner._primary_repair_attempts, planner._max_attempts = shape.repair, 3
    planner._primary_fresh_attempts = int(fresh is not None and not safety)
    planner._primary_safety_reask_attempts = safety
    if edit:
        job = await submitted(service, allow_cloud=True)
    else:
        created, _ = await service.submit(
            actor_id=ACTOR,
            idempotency_key="fresh-end-key",
            submission=GenerationSubmission("áo", n=1, allow_cloud=True),
            images=(),
        )
        await service.wait_idle()
        job = await service.get(ACTOR, created.job_id)
    record = job.record
    evidence = record.get("planner_evidence") or record["failure_evidence"]
    end = End(
        job.state,
        job.reason_code,
        len(rig.editor.calls),
        len(generator.calls),
        record.get("planner_stop"),
        tuple(f"{item['attempt']}:{item['outcome']}" for item in evidence["attempts"]),
    )
    sent = len(shape.replies) + (
        fresh is not None and fresh not in LOCAL_REFUSALS and fresh != SPENT_BUDGET
    )
    assert len(fake.calls) == sent and not fake.steps
    # Every attempt is on record, the fresh one last.
    kinds = [item.partition(":")[0] for item in end.attempts]
    assert kinds == [*shape.kinds, *(() if fresh is None else ("fresh",))]
    # Whatever happened, nothing here may look verified.
    assert job.state is not State.COMPLETED and "pass_proof" not in record
    assert (record.get("result") or {}).get("passed") is not True
    await service.aclose()
    await rig.close()
    return end, job


@pytest.mark.asyncio
@pytest.mark.parametrize("fresh", [None, *WITHOUT_PLAN, *NO_REPLY, SPENT_BUDGET])
@pytest.mark.parametrize("shape", list(SHAPES))
async def test_an_edit_without_a_plan_or_a_fresh_reply_is_sent_once(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: str, fresh: str | None
) -> None:
    """Decision 1076, 164 A; ``None`` is the same edit with the fresh count at 0."""

    end, _ = await ended(project_tmp, monkeypatch, SHAPES[shape], fresh)
    assert (end.state, end.reason, end.editor_calls, end.pictures) == (
        State.COMPLETED_UNVERIFIED,
        "candidate_unverified",
        1,
        0,
    )
    # A ledger built from a reply names the edit job itself, so it needs no label to be sent.
    assert end.planner_stop in {None, PLANNER_STOP_UNUSABLE_REPLY}


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", list(SHAPES))
async def test_an_edit_whose_fresh_call_is_safety_blocked_stops_with_one_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    """Decision 1076, 165 A: a provider's refusal is never bypassed."""

    end, job = await ended(project_tmp, monkeypatch, SHAPES[shape], SAFETY)
    assert end[:5] == (State.FAILED, PLANNER_SAFETY_BLOCKED, 0, 0, None)
    assert end.attempts[-1] == "fresh:safety_blocked"
    assert "correction" not in job.record and job.record["deliverable"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", list(SHAPES))
async def test_a_generation_whose_fresh_call_is_safety_blocked_stops_with_the_same_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    """A picture made after the provider's refusal would bypass it as an edit would."""

    end, _ = await ended(project_tmp, monkeypatch, SHAPES[shape], SAFETY, edit=False)
    assert end[:5] == (State.FAILED, PLANNER_SAFETY_BLOCKED, 0, 0, None)
    assert end.attempts[-1] == "fresh:safety_blocked"


def blocked_first() -> Shape:
    return Shape((ANSWERS[SAFETY],), 1, ("normal",))


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", [True, False], ids=["edit", "generation"])
@pytest.mark.parametrize(
    "fresh", [None, SAFETY, *WITHOUT_PLAN, *NO_REPLY, SPENT_BUDGET, *LOCAL_REFUSALS]
)
async def test_a_blocked_first_call_without_a_later_plan_stops_by_name(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fresh: str | None, edit: bool
) -> None:
    """Decision 1083; ``None`` is the count at 0. Whatever the re-ask ended with, no plan means
    that the provider's refusal still stands."""

    end, job = await ended(
        project_tmp, monkeypatch, blocked_first(), fresh, edit=edit, safety=int(fresh is not None)
    )
    assert end[:5] == (State.FAILED, PLANNER_SAFETY_BLOCKED, 0, 0, None)
    assert end.attempts[0] == "normal:safety_blocked"
    assert "correction" not in job.record and job.record["deliverable"] is None


def reply(row: dict[str, Any] | None = None, **top: Any) -> str:
    """The reply of ``selector_conflict`` without its selector, its one row changed by ``row``.

    Unchanged it is a trusted plan.
    """

    (first,) = json.loads(selector_conflict())["requirements"]
    return changed(requirements=[{**first, **(row or {})}], source_selectors=[], **top)


def partial() -> str:
    return reply({"atomic": False})


def question() -> str:
    """The unbound row empties the plan, so only the question is left."""

    return reply(
        {"excerpt": "absent"},
        clarification={"interpretation": "none", "question": "Which one?"},
    )


def refused_operation() -> str:
    return reply({"change_kind": "object_replace"})


def repair_blocked(first: str) -> Shape:
    return Shape((first, ANSWERS[SAFETY]), 1, ("normal", "repair"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("shape", "fresh"),
    [
        (repair_blocked(partial()), None),
        (repair_blocked(question()), None),
        (blocked_first(), partial()),
        (blocked_first(), question()),
        (blocked_first(), refused_operation()),
    ],
    ids=[
        "partial-then-block",
        "question-then-block",
        "block-then-partial",
        "block-then-question",
        "block-then-operation",
    ],
)
async def test_an_edit_beside_a_block_goes_on_only_from_a_trusted_plan(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: Shape, fresh: str | None
) -> None:
    """Decision 1083: which ledger the other replies left never reopens the plan-less edit."""

    end, job = await ended(project_tmp, monkeypatch, shape, fresh, safety=int(fresh is not None))
    assert end[:5] == (State.FAILED, PLANNER_SAFETY_BLOCKED, 0, 0, None)
    assert "correction" not in job.record and job.record["deliverable"] is None


@pytest.mark.asyncio
async def test_the_same_partial_plan_without_a_block_still_reaches_the_editor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the test above: only the block closes the route."""

    shape = Shape((partial(), NOT_JSON), 1, ("normal", "repair"))
    end, _ = await ended(project_tmp, monkeypatch, shape, None)
    assert (end.state, end.editor_calls) == (State.COMPLETED_UNVERIFIED, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fresh",
    [
        pytest.param(reply(), id="trusted"),
        pytest.param(partial(), id="partial"),
        *(NOT_JSON, SAFETY, "rate-limit", SPENT_BUDGET, "call-ledger"),
    ],
)
async def test_a_blocked_repair_of_a_partial_plan_is_asked_again_once_and_the_edit_follows_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fresh: str
) -> None:
    """The re-ask has the count, key and call-ledger reservation of the one after a first block.

    ``ended`` proves that exactly one further call was booked; a spent window sends none.
    """

    end, job = await ended(project_tmp, monkeypatch, repair_blocked(partial()), fresh, safety=1)
    if fresh != reply():
        assert end[:5] == (State.FAILED, PLANNER_SAFETY_BLOCKED, 0, 0, None)
        return
    assert end.state is State.COMPLETED_UNVERIFIED and end.reason != PLANNER_SAFETY_BLOCKED
    assert end.attempts[-1] == "fresh:succeeded"
    assert "ledger_untrusted" not in (job.record.get("caps") or ())


@pytest.mark.asyncio
@pytest.mark.parametrize("safety", [0, 1])
async def test_a_generation_with_a_partial_plan_beside_a_blocked_repair_still_makes_its_picture(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, safety: int
) -> None:
    """Without an input image the partial plan is used and no further call is made."""

    end, _ = await ended(
        project_tmp, monkeypatch, repair_blocked(partial()), None, edit=False, safety=safety
    )
    assert end.pictures == 1 and end.reason != PLANNER_SAFETY_BLOCKED


@pytest.mark.asyncio
async def test_a_plan_from_the_re_ask_lifts_the_block(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    end, job = await ended(
        project_tmp, monkeypatch, blocked_first(), changed(source_selectors=[]), safety=1
    )
    assert end.state is State.COMPLETED_UNVERIFIED and end.reason != PLANNER_SAFETY_BLOCKED
    assert job.record["planner_evidence"]["requirement_count"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("fresh", list(LOCAL_REFUSALS))
@pytest.mark.parametrize("shape", list(SHAPES))
async def test_an_edit_whose_fresh_call_was_refused_on_this_machine_keeps_the_planner_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: str, fresh: str
) -> None:
    """A call that was never sent is not "no reply from the provider"."""

    end, job = await ended(project_tmp, monkeypatch, SHAPES[shape], fresh)
    assert end[:5] == (State.FAILED, PLANNER_IDENTITY_MISSING, 0, 0, None)
    last = job.record["failure_evidence"]["attempts"][-1]
    assert last["outcome"] == "provider_failure" and last["response_sha256"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", list(SHAPES))
async def test_a_plan_from_the_fresh_call_replaces_the_missing_one(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    """The reply holds one bound row; it is weak evidence, but it is a plan and not a stop."""

    end, job = await ended(project_tmp, monkeypatch, SHAPES[shape], changed(source_selectors=[]))
    assert end.state is State.COMPLETED_UNVERIFIED and end.planner_stop is None
    assert job.record["planner_evidence"]["requirement_count"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("last", "calls"),
    [
        (MergedVlmDouble.malformed({}), 1),
        (PlannerProviderError(Outcome.RATE_LIMITED), 0),
        (PlannerProviderError(Outcome.PROVIDER_FAILURE), 0),
        (PlannerProviderError(Outcome.DEADLINE_EXCEEDED), 0),
        (PlannerProviderError(Outcome.SAFETY_BLOCKED), None),
    ],
    ids=["refused-reply", "rate-limit", "outage", "deadline", "safety"],
)
async def test_the_merged_planner_makes_no_fresh_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, last: Any, calls: int | None
) -> None:
    """Its second call is a re-evaluation, so decision 1076 changes nothing on this route.

    ``calls`` None is a safety block: it stops this route by name too (decision 1083).
    """

    rig = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    service, generator, _ = x03(project_tmp, rig, UNUSABLE_ON)
    # The standalone planner's counts are on; the merged service never reads them.
    service._stages._planner._primary_fresh_attempts = 1
    service._stages._planner._primary_safety_reask_attempts = 1
    transport = TransportDouble(steps=(MergedVlmDouble.malformed({}), last))
    limits: dict[str, Any] = {**FAST, "local_attempts": 2}
    service._stages._merged = MergedGenerationStep(
        service=service_for(transport, planning=fast_planning(), **limits),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    service._stages._merged_edit_target = TARGET
    job = await submitted(service)
    evidence = job.record["failure_evidence" if calls is None else "planner_evidence"]
    kinds = [item["attempt"] for item in evidence["attempts"]]
    assert kinds == ["normal", "reevaluation"]
    if calls is None:
        assert (job.state, job.reason_code) == (State.FAILED, PLANNER_SAFETY_BLOCKED)
        assert generator.calls == rig.editor.calls == [] and "correction" not in job.record
        await service.aclose()
        await rig.close()
        return
    assert job.state is State.COMPLETED_UNVERIFIED and generator.calls == []
    assert len(rig.editor.calls) == calls and ("planner_stop" in job.record) is bool(calls)
    if not calls:
        assert job.record["correction"]["reason"] == "edit_instruction_binding_mismatch"
    await service.aclose()
    await rig.close()


FIRST = attempt_of(HAIKU, outcome=Outcome.INCOMPLETE_COVERAGE, response_sha256="a" * 64)


def silent(outcome: PlannerAttemptOutcome, kind: PlannerAttemptKind, **labels: Any) -> Any:
    attempt = attempt_of(HAIKU, outcome=Outcome.PROVIDER_FAILURE, **labels)
    return attempt.model_copy(update={"outcome": outcome, "attempt": kind})


@pytest.mark.parametrize("outcome", list(PlannerAttemptOutcome))
@pytest.mark.parametrize("kind", list(PlannerAttemptKind))
def test_only_a_safety_blocked_call_gives_the_safety_stop(
    kind: PlannerAttemptKind, outcome: PlannerAttemptOutcome
) -> None:
    """Decision 1083: a call of any kind, and any reply after it that brought no plan."""

    # Copied in, because a validated ledger holds one normal attempt per provider.
    ledger = plain_ledger(FIRST).model_copy(
        update={"planner_attempts": (FIRST, silent(outcome, kind))}
    )
    expected = PLANNER_SAFETY_BLOCKED if outcome is Outcome.SAFETY_BLOCKED else None
    assert [fresh_call_stop(ledger, edit=edit) for edit in (True, False)] == [expected] * 2
    unusable = silent(Outcome.RESPONSE_FAILURE, PlannerAttemptKind.FRESH)
    later = ledger.model_copy(update={"planner_attempts": (*ledger.planner_attempts, unusable)})
    assert [fresh_call_stop(later, edit=edit) for edit in (True, False)] == [expected] * 2


def local_errors(base: type[Exception]) -> set[type[Exception]]:
    """``base`` and every subclass the source defines."""

    found = {base}
    for item in base.__subclasses__():
        if item.__module__.startswith("image_correction."):
            found |= local_errors(item)
    return found


def test_every_local_claude_failure_of_a_fresh_call_is_a_local_failure_and_no_missing_reply() -> (
    None
):
    """The attempt names the error class; a new local error class must be listed as well."""

    # The provider labels the first two with a refusal stage and code; a spent budget is a rate
    # limit in the attempt, whatever its class. A dispatch that expired before the send never
    # reaches an attempt under its own name: the client always reports it as a passed deadline.
    labelled = {
        ClaudePreDispatchError,
        ClaudeNamedEditSlotReservedError,
        ClaudeDispatchExpiredError,
    }
    named = (local_errors(ClaudeSetupError) | local_errors(ClaudeLedgerError)) - (
        labelled | local_errors(ClaudeBudgetExhaustedError)
    )
    assert {ClaudeSetupError, ClaudeLedgerError} < named
    labels: list[dict[str, Any]] = [
        {"provider_failure_detail": error.__name__} for error in sorted(named, key=repr)
    ]
    labels.append(
        {
            "provider_refusal_stage": "client_setup",
            "provider_refusal_code": "claude_setup_refused",
            "provider_failure_detail": "SecretLoadError",
        }
    )
    for item in labels:
        fresh = silent(Outcome.PROVIDER_FAILURE, PlannerAttemptKind.FRESH, **item)
        ledger = plain_ledger(FIRST, fresh)
        assert fresh_call_stop(ledger, edit=True) == PLANNER_IDENTITY_MISSING, item
        assert not edit_reply_unusable(ledger, ORIGINAL), item
        # The first call and its repair keep the rules they had.
        first = silent(Outcome.PROVIDER_FAILURE, PlannerAttemptKind.NORMAL, **item)
        assert fresh_call_stop(plain_ledger(first), edit=True) is None


@pytest.mark.parametrize("detail", [None, "APIConnectionError", "APIStatusError:529"])
def test_a_transport_failure_of_a_fresh_call_is_a_missing_reply(detail: str | None) -> None:
    labels = {} if detail is None else {"provider_failure_detail": detail}
    fresh = silent(Outcome.PROVIDER_FAILURE, PlannerAttemptKind.FRESH, **labels)
    ledger = plain_ledger(FIRST, fresh)
    assert fresh_call_stop(ledger, edit=True) is None and edit_reply_unusable(ledger, ORIGINAL)
