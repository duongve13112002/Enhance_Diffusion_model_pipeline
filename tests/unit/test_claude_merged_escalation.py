"""The Claude route of the merged VLM role over the real escalation controller (M4).

Pre-mortem catalogue ``.tmp/agy-work/m4-pm/REVIEW.md`` (decision 130), classes 1.2, 1.5, 1.6, 2
(budget) and 3.4/3.5 (identity, secrets). The Claude Messages client is the labelled in-process
``FakeClient`` family, the ledger is the real SQLite ledger under the test's project directory,
and ``no_network`` fails any test that opens a socket. Nothing here is live evidence.
Invariant under test: the route only transports; admission, caps and labels stay the
controller's, and every failure leaves as a closed ``claude_*`` code without text or credential.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageClient, ClaudeStageCompletion
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_escalation import ClaudeMergedEscalation
from image_correction.claude_settings import ClaudeSettings
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    render_merged_request,
)
from image_correction.merged_vlm_equivalence import CANDIDATE_STAGE, EQUIVALENCE_STAGE
from image_correction.merged_vlm_service import (
    CLAUDE_BUDGET_EXHAUSTED,
    CLAUDE_LEDGER_REFUSED,
    CLAUDE_SETUP_REFUSED,
    MergedEscalationError,
    MergedVlmService,
)
from image_correction.requirement_planner import PlannerImage, PlannerProviderError
from image_correction.secrets import SecretLoadError
from tests.support.call_waits import CALL_WAIT_SECONDS
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    DummySecretLoader,
    FakeClient,
    client,
    image,
    message,
    request,
)
from tests.unit.merged_vlm_escalation_doubles import reply_for_payload
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    GEN_PROMPT,
    TransportDouble,
    fast_planning,
    natural,
    service_for,
    step_for,
)
from tests.unit.test_claude_escalation import ScriptedClaude, escalation_raw, outcomes

pytestmark = pytest.mark.usefixtures("no_network")

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD = {"cat_c": "wanted", "hat_c": "excluded"}
JOB = "esc-job-1"
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def merged_settings(
    *, repair: int = 1, roles: tuple[str, ...] = ("merged_vlm",), **budget: int
) -> ClaudeSettings:
    raw = escalation_raw(roles=roles, **budget)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = repair
    return ClaudeSettings.model_validate(raw)


def stack(
    root: Path,
    fake: FakeClient | None = None,
    *,
    configured: ClaudeSettings | None = None,
    secret: DummySecretLoader | None = None,
) -> tuple[ClaudeMergedEscalation, ClaudeEscalationController, ClaudeCallLedger, FakeClient]:
    fake = fake or FakeClient()
    transport, store, _ = client(
        root, configured=configured or merged_settings(), fake=fake, secret=secret
    )
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    return ClaudeMergedEscalation(controller), controller, store, fake


def call_args(**updates: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "system_text": "You judge concepts. Return the requested JSON.",
        "user_text": '{"prompt": "a red cat"}',
        "response_schema": SCHEMA,
        "image": None,
        "prompt_revision": "merged_vlm_v03",
        "job_id": JOB,
        "owner_run_id": "run-1",
        "trigger": "per_request",
        "repair": False,
    }
    args.update(updates)
    return args


async def complete(route: ClaudeMergedEscalation, **updates: Any) -> Any:
    """One route call; the deadline is 30 s from now unless the test gives one."""

    args = call_args(**updates)
    args.setdefault("deadline", asyncio.get_running_loop().time() + 30.0)
    return await route.complete(**args)


@pytest.mark.asyncio
async def test_check_calls_book_only_in_the_routes_own_window_and_role(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp)
    merged = await complete(route)
    args = call_args()
    del args["image"], args["repair"]
    args["deadline"] = asyncio.get_running_loop().time() + 30.0
    extraction = await route.complete_text(**args, stage=CANDIDATE_STAGE)
    equivalence = await route.complete_text(**args, stage=EQUIVALENCE_STAGE)
    booked = rows(store)
    assert [row[:2] for row in booked] == [
        (merged.call_id, "merged_vlm"),
        (extraction.call_id, "merged_vlm"),
        (equivalence.call_id, "merged_vlm"),
    ]
    assert len({row[0] for row in booked}) == len(booked)


@pytest.mark.asyncio
async def test_budget_refusal_of_text_call_never_dispatches(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp, configured=merged_settings(max_calls_per_job=3))
    for index in range(3):
        await complete(route, owner_run_id=f"reservation-{index}")
    args = call_args(owner_run_id="extraction-first")
    del args["image"], args["repair"]
    args["deadline"] = asyncio.get_running_loop().time() + 30.0
    with pytest.raises(MergedEscalationError) as refused:
        await route.complete_text(**args, stage=CANDIDATE_STAGE)
    assert refused.value.code == CLAUDE_BUDGET_EXHAUSTED
    assert refused.value.sent is False
    assert len(rows(store)) == 3


@pytest.mark.asyncio
async def test_unrecognized_text_stage_makes_no_reservation(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp)
    args = call_args()
    del args["image"], args["repair"]
    args["deadline"] = asyncio.get_running_loop().time() + 30.0
    with pytest.raises(MergedEscalationError) as refused:
        await route.complete_text(**args, stage="verification")
    assert refused.value.sent is False
    assert rows(store) == []


def rows(store: ClaudeCallLedger) -> list[tuple[str, str, str]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT call_id, role, state FROM claude_call_reservations ORDER BY rowid"
        ).fetchall()


def planner_image() -> PlannerImage:
    source = image()
    return PlannerImage(
        image_id=source.image_id,
        sha256=source.sha256,
        media_type="image/png",
        width=source.width,
        height=source.height,
        data=source.data,
    )


# ----------------------------------------------------------------------------- admission


def test_the_route_needs_the_merged_role_switch(project_tmp: Path) -> None:
    # Catalogue 1.3: a profile without the role composes no route.
    transport, store, _ = client(
        project_tmp, configured=merged_settings(roles=("planner",)), fake=FakeClient()
    )
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)

    with pytest.raises(ClaudeSetupError, match="merged VLM"):
        ClaudeMergedEscalation(controller)


def test_the_controller_needs_cloud_policy(project_tmp: Path) -> None:
    # Catalogue 1.2: without allow_cloud there is no controller, hence no route.
    transport, store, _ = client(project_tmp, configured=merged_settings(), fake=FakeClient())

    with pytest.raises(ClaudeSetupError):
        ClaudeEscalationController(transport, store, allow_cloud=False)


def test_the_route_reads_its_switches_from_the_controller(project_tmp: Path) -> None:
    route, controller, _, _ = stack(project_tmp)

    assert route.per_request and route.repair_attempts == 1
    assert route.descriptor.model_id == controller.model_id == "claude-haiku-5-5"
    off, *_ = stack(project_tmp / "off", configured=merged_settings(repair=0))
    assert off.repair_attempts == 0


@pytest.mark.asyncio
async def test_a_repair_is_refused_when_the_profile_allows_none(project_tmp: Path) -> None:
    route, _, store, fake = stack(project_tmp, configured=merged_settings(repair=0))

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, repair=True)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and rows(store) == []


# ----------------------------------------------------------------------------- the call


@pytest.mark.asyncio
async def test_one_call_is_reserved_under_the_merged_role_and_returns_the_verified_model(
    project_tmp: Path,
) -> None:
    route, _, store, fake = stack(project_tmp)

    reply = await complete(route)

    assert reply.model_id == "claude-haiku-5-5" and json.loads(reply.content) == {"answer": "ok"}
    ((call_id, role, state),) = rows(store)
    assert (role, state) == ("merged_vlm", "succeeded") and call_id.startswith(
        "claude-escalation-merged:"
    )
    assert store.escalation_counts(JOB)["job_consumed_or_held"] == 1
    (sent,) = fake.calls
    assert sent["model"] == "claude-haiku-5-5"
    assert [b for b in sent["messages"][0]["content"] if b["type"] == "image"] == []
    assert outcomes(store) == []  # a call is not a local outcome


@pytest.mark.asyncio
async def test_an_edit_call_carries_the_source_image_once(project_tmp: Path) -> None:
    route, _, _, fake = stack(project_tmp)

    await complete(route, image=planner_image())

    blocks = fake.calls[0]["messages"][0]["content"]
    assert [b["type"] for b in blocks].count("image") == 1
    assert blocks[0] == {"type": "text", "text": "IMAGE_LABEL: SOURCE"}


@pytest.mark.asyncio
async def test_a_reply_whose_identity_is_not_verified_is_never_labelled_with_the_claude_model(
    project_tmp: Path,
) -> None:
    # Catalogue 3.4: the receipt flag, not the configured name, vouches for the model.
    route, controller, _, _ = stack(project_tmp)

    async def unverified(*args: Any, **kwargs: Any) -> ClaudeStageCompletion[Any]:
        return ClaudeStageCompletion({}, "{}", "0" * 64, {"response_identity_verified": False})

    controller.complete = unverified  # type: ignore[method-assign]

    reply = await complete(route)

    assert reply.model_id != route.descriptor.model_id


@pytest.mark.asyncio
async def test_a_response_naming_another_model_is_refused_by_the_client(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp, FakeClient(message(model="claude-3-haiku-20240307")))

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    assert raised.value.code == "claude_response_failure" and raised.value.sent
    assert [state for _, _, state in rows(store)] == ["succeeded"]  # an HTTP 200 still counts


# ----------------------------------------------------------------------------- failures


@pytest.mark.asyncio
async def test_a_credential_failure_is_a_setup_refusal_before_any_reservation(
    project_tmp: Path,
) -> None:
    secret = DummySecretLoader(SecretLoadError())
    route, _, store, fake = stack(project_tmp, secret=secret)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and rows(store) == []


@pytest.mark.asyncio
async def test_a_failure_never_carries_the_credential_or_the_prompt(project_tmp: Path) -> None:
    # Catalogue 3.5: the text of the underlying failure is dropped.
    route, _, _, _ = stack(
        project_tmp, FakeClient(message(f"leak {DUMMY_KEY} and the prompt a red cat"))
    )

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    shown = f"{raised.value!s} {raised.value.args!r} {raised.value.code}"
    assert DUMMY_KEY not in shown and "a red cat" not in shown
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


@pytest.mark.asyncio
async def test_an_exhausted_budget_is_refused_without_a_call(project_tmp: Path) -> None:
    route, _, store, fake = stack(
        project_tmp, configured=merged_settings(repair=0, max_calls_per_job=1)
    )
    await complete(route)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, owner_run_id="run-2")

    error = raised.value
    assert (error.code, error.sent) == (CLAUDE_BUDGET_EXHAUSTED, False)
    assert error.escalation_failure_code is not None and len(fake.calls) == 1
    assert [state for _, _, state in rows(store)] == ["succeeded"]


@pytest.mark.asyncio
async def test_a_call_that_reached_no_server_does_not_consume_the_caps(project_tmp: Path) -> None:
    # Catalogue 2.6: a timeout with no status line is `no_response` and counts toward nothing.
    route, _, store, fake = stack(
        project_tmp,
        ScriptedClaude(TimeoutError("no status line")),
        configured=merged_settings(repair=0, max_calls_per_job=1),
    )

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    assert raised.value.code == "claude_deadline_exceeded" and raised.value.sent
    assert [state for _, _, state in rows(store)] == ["no_response"]
    assert store.escalation_counts(JOB)["job_consumed_or_held"] == 0
    fake.steps.append(message())  # type: ignore[attr-defined]
    await complete(route, owner_run_id="run-2")  # the cap of one is still free


@pytest.mark.asyncio
async def test_an_already_passed_deadline_is_a_closed_deadline_code(project_tmp: Path) -> None:
    route, _, _, fake = stack(project_tmp)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, deadline=asyncio.get_running_loop().time() - 1.0)

    assert raised.value.code == "claude_deadline_exceeded" and fake.calls == []


@pytest.mark.asyncio
async def test_cancelling_during_the_call_settles_the_ledger_row(project_tmp: Path) -> None:
    # Catalogue 2.5/4.3.
    entered = asyncio.Event()
    release = asyncio.Event()

    class HangingClaude(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            entered.set()
            await release.wait()
            return message()

    fake = HangingClaude()
    route, _, store, _ = stack(project_tmp, fake)

    task = asyncio.create_task(
        complete(route, deadline=asyncio.get_running_loop().time() + CALL_WAIT_SECONDS * 2)
    )
    started = asyncio.create_task(entered.wait())
    try:
        done, _ = await asyncio.wait(
            (started, task), timeout=CALL_WAIT_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        if task in done and not task.cancelled():
            task.result()
        assert started in done and task not in done, "the call never dispatched before the cancel"

        task.cancel()
        done, _ = await asyncio.wait((task,), timeout=CALL_WAIT_SECONDS)
        assert task in done, "cancelled call did not finish"
        with pytest.raises(asyncio.CancelledError):
            task.result()
    finally:
        release.set()
        for pending in (started, task):
            if not pending.done():
                pending.cancel()
        await asyncio.gather(started, task, return_exceptions=True)

    assert [state for _, _, state in rows(store)] == ["ambiguous"]
    assert fake.closed and len(fake.calls) == 1


# ----------------------------------------------------------------------------- ids and resume


@pytest.mark.asyncio
async def test_first_repair_and_trigger_calls_have_distinct_ids_and_a_replay_is_refused(
    project_tmp: Path,
) -> None:
    # Catalogue 2.4.
    route, _, store, fake = stack(project_tmp, configured=merged_settings(max_calls_per_job=3))
    await complete(route)
    await complete(route, repair=True)
    ids = [call_id for call_id, _, _ in rows(store)]
    assert len(set(ids)) == 2

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)  # the same call again: the id is already settled

    assert raised.value.code == CLAUDE_LEDGER_REFUSED
    assert len(fake.calls) == 2 and [call_id for call_id, _, _ in rows(store)] == ids


@pytest.mark.asyncio
async def test_a_window_call_and_a_per_request_call_of_one_run_do_not_collide(
    project_tmp: Path,
) -> None:
    route, _, store, _ = stack(project_tmp)
    await complete(route, trigger="per_request")
    await complete(route, trigger="failure_rate_window")

    assert len({call_id for call_id, _, _ in rows(store)}) == 2


@pytest.mark.asyncio
async def test_a_resumed_job_retries_an_interrupted_call_under_a_replacement_id(
    project_tmp: Path,
) -> None:
    # Catalogue 1.5: the interrupted call is exempt from the job cap, not charged twice.
    route, _, store, fake = stack(project_tmp)
    await complete(route)
    ((original, _, _),) = rows(store)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("UPDATE claude_call_reservations SET state='dispatch_started'")
        connection.commit()
    assert store.exempt_interrupted_escalation_calls(JOB) >= 1

    await complete(route)

    ids = [call_id for call_id, _, _ in rows(store)]
    assert ids == [original, f"{original}.r1"] and len(fake.calls) == 2
    assert store.escalation_counts(JOB)["job_consumed_or_held"] == 1


# ----------------------------------------------------------------------------- caps


@pytest.mark.asyncio
async def test_sdk_retries_weigh_into_the_job_cap(project_tmp: Path) -> None:
    # Catalogue 2.3: with one SDK retry a logical call reserves two attempts.
    raw = escalation_raw(roles=("merged_vlm",), max_calls_per_job=4)
    raw["sdk_max_retries"] = 1
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    route, _, _, fake = stack(project_tmp, configured=ClaudeSettings.model_validate(raw))

    await complete(route)
    await complete(route, repair=True)

    # Two logical calls weigh four attempts: a third is refused although only two rows exist.
    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, owner_run_id="run-3")
    assert raised.value.code == CLAUDE_BUDGET_EXHAUSTED and not raised.value.sent
    assert len(fake.calls) == 2


_EXAMPLE = itertools.count()


@given(plan=st.lists(st.sampled_from(["merged", "repair", "verification"]), min_size=1, max_size=7))
@settings(
    max_examples=20,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
def test_property_the_merged_calls_and_verification_never_pass_the_per_job_cap(
    project_tmp: Path, plan: list[str]
) -> None:
    # Catalogue 2.1: whatever order the roles ask in, the shared cap of three holds.
    root = project_tmp / f"example-{next(_EXAMPLE)}"
    route, controller, store, fake = stack(
        root,
        configured=merged_settings(roles=("merged_vlm", "verification"), max_calls_per_job=3),
    )

    async def scenario() -> list[bool]:
        done: list[bool] = []
        for index, kind in enumerate(plan):
            try:
                if kind == "verification":
                    await controller.complete(
                        request(role="verification", call_id=f"verify-{index}"),
                        dict,
                        job_id=JOB,
                        trigger="per_request",
                    )
                else:
                    await complete(route, owner_run_id=f"run-{index}", repair=kind == "repair")
                done.append(True)
            except (MergedEscalationError, PlannerProviderError):
                done.append(False)
        return done

    done = asyncio.run(scenario())

    assert done == [True] * min(len(plan), 3) + [False] * max(len(plan) - 3, 0)
    assert len(fake.calls) == min(len(plan), 3)
    assert store.escalation_counts(JOB)["job_consumed_or_held"] <= 3


@pytest.mark.asyncio
async def test_concurrent_jobs_cannot_pass_the_day_cap(project_tmp: Path) -> None:
    # Catalogue 2.2: ten concurrent jobs against a day cap of two admit exactly two calls.
    raw = escalation_raw(roles=("merged_vlm",), max_calls_per_job=1, max_calls_per_day=2)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 0
    route, _, store, fake = stack(project_tmp, configured=ClaudeSettings.model_validate(raw))

    async def one(index: int) -> bool:
        try:
            await complete(route, job_id=f"job-{index}", owner_run_id=f"run-{index}")
        except MergedEscalationError as error:
            assert error.code == CLAUDE_BUDGET_EXHAUSTED and not error.sent
            return False
        return True

    results = await asyncio.gather(*(one(index) for index in range(10)))

    assert sum(results) == 2 and len(fake.calls) == 2
    assert store.escalation_counts("job-0")["consumed_or_held_24h"] == 2


# ----------------------------------------------------------------------------- window gate


@pytest.mark.asyncio
async def test_a_window_route_of_this_role_does_not_route_a_role_that_is_off(
    project_tmp: Path,
) -> None:
    # Catalogue 1.6: the routes table keys on the job; the role switch gates every read.
    route, controller, store, _ = stack(project_tmp)
    for index in range(10):
        store.record_local_outcome(f"w{index}", "merged_vlm", index < 5)

    assert await route.window_route(JOB) is True
    assert await controller.window_route(JOB, "verification") is None  # verification is off
    assert await controller.window_route(JOB, "planner") is None


@pytest.mark.asyncio
async def test_the_window_counts_the_merged_role_once_per_job(project_tmp: Path) -> None:
    route, *_ = stack(project_tmp)
    for index in range(10):
        await route.record_local(f"job-{index}", failed=index < 5)
        await route.record_local(f"job-{index}", failed=False)  # a second report of the job

    assert await route.window_route("next-job") is True


# ----------------------------------------------------------------------------- projection


def _rendered() -> Any:
    request_ = build_merged_request(
        natural(GEN_PROMPT),
        (CAT, HAT),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=MergedVlmLimits(8, 600, 160),
        source_image=None,
    )
    return render_merged_request(request_)


_DROPPED = {"maxLength", "minLength", "maxItems", "pattern", "minimum", "maximum"}


def _keys(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return set(value) | set().union(*(_keys(item) for item in value.values()), set())
    if isinstance(value, (list, tuple)):
        return set().union(*(_keys(item) for item in value), set())
    return set()


def test_the_merged_schema_is_projected_offline_without_the_bounds_the_wire_cannot_carry(
    project_tmp: Path,
) -> None:
    # Research item (b): `prepare` is offline; the dropped bounds stay with our own parser.
    from image_correction.claude_client import ClaudeStageRequest

    rendered = _rendered()
    transport, _, _ = client(project_tmp, configured=merged_settings(), fake=FakeClient())
    assert isinstance(transport, ClaudeStageClient)

    kwargs, receipt = transport.prepare(
        ClaudeStageRequest(
            "merged_vlm",
            "claude-escalation-merged:probe",
            rendered.prompt_revision.replace("+", "-"),
            rendered.system_text,
            rendered.user_text,
            rendered.response_schema,
        ),
        escalation=True,
    )

    projected = kwargs["output_config"]["format"]["schema"]
    assert _keys(rendered.response_schema) & _DROPPED
    assert not _keys(projected) & _DROPPED
    assert receipt["response_identity_verified"] is False and receipt["schema_sha256"]


@pytest.mark.asyncio
async def test_a_reply_beyond_a_dropped_bound_is_refused_by_our_parser_not_the_wire(
    project_tmp: Path,
) -> None:
    # The Claude client validates with ``dict`` only, so the contract parser is the authority.
    long_reason = "x" * 300

    def payload_reply(user_text: str) -> str:
        reply = json.loads(reply_for_payload(json.loads(user_text), GOLD))
        reply["concepts"][0]["reason"] = long_reason
        return json.dumps(reply)

    class Echo(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            text = kwargs["messages"][0]["content"][-1]["text"]
            return message(payload_reply(text))

    route, _, _, fake = stack(project_tmp, Echo(), configured=merged_settings(repair=0))
    local = TransportDouble(default=MergedVlmDouble.outage())
    service = service_for(local, planning=fast_planning(), escalation=route, **FAST)

    outcome = await service.run(
        step_for(concepts=(CAT, HAT), allow_cloud=True, escalation_job_id=JOB)
    )

    assert len(fake.calls) == 1 and outcome.reply is None
    assert outcome.failure == "concept_reason"


@pytest.mark.asyncio
async def test_the_service_over_the_real_controller_accepts_a_good_reply_and_repairs_a_bad_one(
    project_tmp: Path,
) -> None:
    class Oracle(FakeClient):
        bad_first = True

        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            payload = json.loads(kwargs["messages"][0]["content"][-1]["text"])
            payload = payload.get("request", payload)
            bad = self.bad_first and len(self.calls) == 1
            return message(reply_for_payload(payload, GOLD, bad_plan=bad))

    route, _, store, fake = stack(project_tmp, Oracle())
    local = TransportDouble(default=MergedVlmDouble.outage())
    service = service_for(
        local, planning=fast_planning(), escalation=route, escalation_timeout_seconds=5.0
    )

    outcome = await service.run(
        step_for(concepts=(CAT, HAT), allow_cloud=True, escalation_job_id=JOB)
    )

    assert outcome.failure is None and outcome.call.route == "claude"
    label = outcome.call.escalation
    assert label is not None and (label.claude_calls, label.repaired) == (2, True)
    assert [role for _, role, _ in rows(store)] == ["merged_vlm", "merged_vlm"]
    assert store.escalation_counts(JOB)["job_consumed_or_held"] == 2
    assert isinstance(service, MergedVlmService) and len(fake.calls) == 2
