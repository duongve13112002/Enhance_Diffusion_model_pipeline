"""Merged VLM service: lifecycle, retries, deadlines, admission, failure meaning (M3a).

Pre-mortem attack classes 4 (failure and availability) and 7 (concurrency and lifecycle) of
``.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md``. Every reply comes from the labelled
``MergedVlmDouble`` behind ``TransportDouble``; nothing here is live evidence of any model.
Invariant under test: a failed call has no verdicts, no surviving reference and, when it was asked
for the plan, no trusted ledger; every exit releases the lease.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Sequence
from contextlib import asynccontextmanager
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_references import MERGED_VLM_UNAVAILABLE
from image_correction.merged_concept_evidence import MergedConceptEvidence
from image_correction.merged_vlm_contract import (
    MergedReplyError,
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    parse_merged_reply,
    render_merged_request,
)
from image_correction.merged_vlm_references import ConceptBinding, build_merged_evidence
from image_correction.merged_vlm_service import (
    MERGED_VLM_UNAVAILABLE as LEDGER_CODE,
)
from image_correction.merged_vlm_service import (
    MODEL_MISMATCH,
    STAGE_DEADLINE,
    MergedPlanningLimits,
    MergedStepOutcome,
    QwenMergedTransport,
)
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.requirement_ledger import (
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerImage,
    PlannerProviderError,
)
from tests.support.merged_vlm_double import MalformedKind, MergedVlmDouble
from tests.unit.merged_vlm_service_doubles import (
    DESCRIPTOR,
    FAST,
    GEN_PROMPT,
    TAG_PROMPT,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
    step_for,
    tags,
)

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD = {"cat_c": "wanted", "hat_c": "excluded"}
# The closed parser code each scripted malformed reply must end in (11 kinds of the contract).
MALFORMED_CODES: dict[str, str] = {
    "not_json": "not_json",
    "missing_concept": "concept_id_set",
    "extra_concept": "concept_id_set",
    "repeated_concept": "concept_id_set",
    "unknown_concept": "concept_id_set",
    "bad_verdict": "concept_verdict",
    "blank_reason": "concept_reason",
    "wrong_version": "contract_version",
    "plan_missing": "plan_missing",
    "plan_unexpected": "plan_unexpected",
    "extra_key": "reply_keys",
}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def execute(
    transport: TransportDouble,
    text: str = GEN_PROMPT,
    *,
    concepts: Sequence[RetrievedConcept] = (CAT, HAT),
    mode: Any = "generate",
    planning: MergedPlanningLimits | None = None,
    **updates: Any,
) -> MergedStepOutcome:
    service = service_for(transport, planning=planning or fast_planning(), **{**FAST, **updates})
    return await service.run(step_for(text, mode=mode, concepts=concepts))


# ----------------------------------------------------------------------------- success


def test_a_good_reply_gives_a_trusted_ledger_verdicts_and_the_prompt() -> None:
    transport = TransportDouble(default=oracle(GOLD, prompt="a red cat sitting"))

    outcome = run(execute(transport))

    assert outcome.plan_requested and outcome.ledger_trusted and outcome.failure is None
    assert outcome.ledger.status is LedgerStatus.COMPLETE
    assert outcome.prompt == "a red cat sitting"
    assert outcome.reply is not None
    assert [(j.concept_id, j.verdict) for j in outcome.reply.judgements] == list(GOLD.items())
    call = outcome.call
    assert (call.route, call.model, call.calls) == ("local", DESCRIPTOR.model_id, 1)
    assert [item.stage for item in call.replies] == ["merged_vlm"]
    assert [item.outcome for item in outcome.attempts] == [PlannerAttemptOutcome.SUCCEEDED]
    assert transport.owners == ["job-1"] and transport.open_calls == 0


def test_the_transport_receives_deadlines_with_the_cleanup_reserve_after_the_work() -> None:
    transport = TransportDouble(default=oracle(GOLD))

    run(execute(transport, planning=fast_planning(cleanup_timeout_seconds=0.07)))

    ((deadline, work_deadline),) = transport.deadlines
    assert deadline - work_deadline == pytest.approx(0.07)


# ----------------------------------------------------------------------------- failure codes


def test_transport_outage_fails_closed_with_closed_failure_code() -> None:
    transport = TransportDouble(default=MergedVlmDouble.outage())

    outcome = run(execute(transport))

    assert outcome.failure == PlannerAttemptOutcome.PROVIDER_FAILURE.value
    assert outcome.reply is None and outcome.prompt is None and outcome.call.calls == 1
    assert outcome.call.replies == () and transport.open_calls == 0
    assert [item.outcome for item in outcome.attempts] == [PlannerAttemptOutcome.PROVIDER_FAILURE]


def test_a_transport_defect_is_the_closed_provider_failure_and_releases_the_lease() -> None:
    transport = TransportDouble(steps=[RuntimeError("CUDA out of memory")])
    service = service_for(transport, planning=fast_planning(), **FAST)

    outcome = run(service.run(step_for(GEN_PROMPT, concepts=[CAT])))

    assert outcome.failure == "provider_failure"
    assert "CUDA" not in repr(outcome.attempts) and "CUDA" not in repr(outcome.call)
    assert transport.open_calls == 0 and service.snapshot().active == 0


def test_a_qwen_deadline_is_not_retried_and_a_spent_budget_launches_no_second_attempt() -> None:
    transport = TransportDouble(steps=["hang"], default=oracle(GOLD))
    started = time.monotonic()

    outcome = run(execute(transport, local_attempts=2))

    assert time.monotonic() - started < 1.0
    assert outcome.failure == PlannerAttemptOutcome.DEADLINE_EXCEEDED.value
    assert outcome.call.calls == 1 and len(transport.attempts) == 1
    assert transport.open_calls == 0


def test_stage_deadline_aborts_hanging_transport_and_releases_resources() -> None:
    transport = TransportDouble(default="stuck")
    service = service_for(transport, planning=fast_planning(), **FAST)
    started = time.monotonic()

    outcome = run(service.run(step_for(GEN_PROMPT, concepts=[CAT])))

    # The transport ignores its own deadline: the derived stage budget ends the call.
    assert time.monotonic() - started < service.stage_seconds + 0.5
    assert outcome.failure == STAGE_DEADLINE and outcome.reply is None
    assert transport.open_calls == 0 and service.snapshot().active == 0
    assert not outcome.ledger_trusted and outcome.plan_requested


@pytest.mark.parametrize("kind", sorted(set(MALFORMED_CODES) - {"plan_unexpected"}))
def test_malformed_replies_map_to_all_11_closed_parser_codes(kind: MalformedKind) -> None:
    transport = TransportDouble(default=MergedVlmDouble.malformed(GOLD, kind))
    # ``plan_unexpected`` is only malformed when no plan was asked for.
    text, concepts = (
        (TAG_PROMPT, [CAT, HAT]) if kind == "plan_unexpected" else (GEN_PROMPT, [CAT, HAT])
    )
    step = step_for(text, concepts=concepts, original=tags() if kind == "plan_unexpected" else None)
    service = service_for(transport, planning=fast_planning(), **FAST)

    outcome = run(service.run(step))

    assert outcome.failure == MALFORMED_CODES[kind]
    assert outcome.reply is None and outcome.call.calls == 1
    assert [item.outcome for item in outcome.attempts] == [PlannerAttemptOutcome.SCHEMA_FAILURE]
    # The received text is kept as evidence (digest-bound), never interpreted.
    assert len(outcome.call.replies) == 1


def test_an_unexpected_plan_is_refused_by_the_explicit_without_plan_contract() -> None:
    # Typed prompt syntax no longer gives the service a model-free trusted ledger.
    # Exercise the without-plan parser directly with its explicit application contract.
    rendered = render_merged_request(
        build_merged_request(
            tags(),
            (CAT, HAT),
            mode="generate",
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=MergedVlmLimits(
                max_concepts_per_call=8, description_max_characters=40, max_reason_characters=60
            ),
        )
    )
    content = MergedVlmDouble.malformed(GOLD, "plan_unexpected")(rendered)
    with pytest.raises(MergedReplyError) as caught:
        parse_merged_reply(content, rendered.request, max_response_bytes=65_536)
    assert caught.value.code == "plan_unexpected"


def test_partial_concept_reply_fails_closed_with_concept_missing_id() -> None:
    transport = TransportDouble(default=MergedVlmDouble.malformed(GOLD, "missing_concept"))

    outcome = run(execute(transport))

    assert outcome.failure == "concept_id_set" and outcome.reply is None
    evidence = _evidence(outcome, ["cat_c", "hat_c"])
    assert all(not row.keep and row.drop_code == "merged_vlm_unavailable" for row in evidence.rows)


def test_a_reply_over_the_response_bound_is_the_closed_response_failure() -> None:
    transport = TransportDouble(default=oracle(GOLD))

    outcome = run(execute(transport, planning=fast_planning(max_response_bytes=64)))

    assert outcome.failure == "response_too_large"
    (attempt,) = outcome.attempts
    assert attempt.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert attempt.qwen_failure_code is PlannerQwenFailureCode.RESPONSE_TOO_LARGE


def test_a_reply_from_another_model_is_refused_and_kept_as_evidence() -> None:
    transport = TransportDouble(default=oracle(GOLD), model_id="some-other-model")

    outcome = run(execute(transport))

    assert outcome.failure == MODEL_MISMATCH and outcome.reply is None
    assert outcome.attempts[0].qwen_failure_code is PlannerQwenFailureCode.MODEL_MISMATCH
    assert len(outcome.call.replies) == 1


# ----------------------------------------------------------------------------- retries


def test_retry_loop_executes_up_to_local_attempts_within_stage_deadline() -> None:
    transport = TransportDouble(
        steps=[MergedVlmDouble.malformed(GOLD, "not_json")], default=oracle(GOLD)
    )

    outcome = run(execute(transport, local_attempts=2))

    assert outcome.failure is None and outcome.call.calls == 2
    assert transport.attempts == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REEVALUATION]
    assert [item.outcome for item in outcome.attempts] == [
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.SUCCEEDED,
    ]
    # Both received texts are kept; the accepted one is the last.
    assert len(outcome.call.replies) == 2
    assert outcome.call.replies[-1].sha256 == outcome.reply.sha256  # type: ignore[union-attr]


def test_retry_exhaustion_keeps_the_last_failure_and_no_verdicts() -> None:
    transport = TransportDouble(default=MergedVlmDouble.malformed(GOLD, "not_json"))

    outcome = run(execute(transport, local_attempts=2))

    assert outcome.failure == "not_json" and outcome.call.calls == 2
    assert outcome.reply is None and not outcome.ledger_trusted
    assert len(transport.attempts) == 2


def test_a_single_local_attempt_makes_one_call_and_no_retry() -> None:
    transport = TransportDouble(default=MergedVlmDouble.malformed(GOLD, "not_json"))

    outcome = run(execute(transport, local_attempts=1))

    assert outcome.call.calls == 1 and len(transport.attempts) == 1


def test_stale_plan_from_failed_attempt_never_bleeds_into_retry_outcome() -> None:
    # Attempt 1: a valid reply whose plan is not trusted (phantom excerpt). Attempt 2: a defect.
    phantom = {
        "coverage_complete": True,
        "requirements": [{"atomic": True, "segment": 0, "excerpt": "blue dog", "kind": "entity"}],
        "non_visual": [],
    }
    transport = TransportDouble(steps=[oracle(GOLD, plan=phantom), RuntimeError("socket closed")])

    outcome = run(execute(transport, local_attempts=2))

    assert outcome.failure == "provider_failure"
    assert not outcome.ledger_trusted and outcome.plan_requested
    assert outcome.ledger.status is not LedgerStatus.COMPLETE or (
        outcome.ledger.coverage_verdict.value != "trusted"
    )
    # The earlier attempt's phantom requirement is not in the review ledger.
    assert all("blue dog" not in item.source.excerpt for item in outcome.ledger.requirements)
    assert outcome.reply is None


# ----------------------------------------------------------------------------- failure meaning


def test_plan_required_failure_causes_planner_incomplete_block() -> None:
    transport = TransportDouble(default=MergedVlmDouble.outage())

    outcome = run(execute(transport, GEN_PROMPT))

    # Asked for the plan: no trusted ledger exists, the caller ends planner_incomplete / capped.
    assert outcome.plan_requested and not outcome.ledger_trusted
    assert outcome.ledger.status is not LedgerStatus.COMPLETE
    assert outcome.failure == "provider_failure"
    assert any(item.code == LEDGER_CODE for item in outcome.ledger.diagnostics)


def test_structured_prompt_outage_keeps_the_ledger_untrusted_and_caps_references() -> None:
    transport = TransportDouble(default=MergedVlmDouble.outage())
    service = service_for(transport, planning=fast_planning(), **FAST)

    outcome = run(service.run(step_for(TAG_PROMPT, original=tags(), concepts=[CAT, HAT])))

    assert outcome.plan_requested and not outcome.ledger_trusted
    assert outcome.ledger.status is not LedgerStatus.COMPLETE
    assert outcome.failure == "provider_failure" and outcome.reply is None
    evidence = _evidence(outcome, ["cat_c", "hat_c"], ledger_sha=outcome.ledger.sha256)
    assert evidence.status == "unavailable" and evidence.failure == "provider_failure"
    assert {row.drop_code for row in evidence.rows} == {MERGED_VLM_UNAVAILABLE}
    assert not any(row.keep for row in evidence.rows)


def test_telemetry_keeps_planner_incomplete_and_merged_vlm_unavailable_distinct() -> None:
    required = run(execute(TransportDouble(default=MergedVlmDouble.outage())))
    shortcut = run(
        service_for(
            TransportDouble(default=MergedVlmDouble.outage()), planning=fast_planning(), **FAST
        ).run(step_for(TAG_PROMPT, original=tags(), concepts=[CAT]))
    )

    assert (required.plan_requested, required.ledger_trusted) == (True, False)
    assert (shortcut.plan_requested, shortcut.ledger_trusted) == (True, False)
    assert any(item.code == LEDGER_CODE for item in required.ledger.diagnostics)
    assert any(item.code == LEDGER_CODE for item in shortcut.ledger.diagnostics)


def _evidence(
    outcome: MergedStepOutcome, ids: Sequence[str], *, ledger_sha: str | None = None
) -> MergedConceptEvidence:
    return build_merged_evidence(
        outcome.call,
        rule_net={},
        binding=ConceptBinding({item: (f"t-{item}",) for item in ids}),
        ledger_sha256=ledger_sha or outcome.ledger.sha256,
    )


# ----------------------------------------------------------------------------- admission, lifecycle


def test_bounded_admission_rejects_with_planner_busy_error_when_queue_full() -> None:
    async def scenario() -> tuple[Any, ...]:
        transport = TransportDouble(default=oracle(GOLD), delay=0.15)
        service = service_for(
            transport,
            planning=fast_planning(max_concurrent_requests=1, max_queue_depth=1),
            local_timeout_seconds=2.0,
            escalation_timeout_seconds=0.2,
        )
        first = asyncio.create_task(service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT])))
        second = asyncio.create_task(service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT])))
        await asyncio.sleep(0.05)
        with pytest.raises(PlannerBusyError):
            await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
        done = await asyncio.gather(first, second)
        return done, service.snapshot(), transport

    done, snapshot, transport = run(scenario())

    assert all(item.failure is None for item in done)
    assert (snapshot.admitted, snapshot.completed, snapshot.rejected) == (2, 2, 1)
    assert snapshot.active == 0 and snapshot.max_active == 1
    assert transport.peak_open == 1 and transport.open_calls == 0


def test_asyncio_cancellation_releases_gpu_lease_and_cleans_up() -> None:
    async def scenario() -> tuple[Any, ...]:
        transport = TransportDouble(steps=["stuck"], default=oracle(GOLD))
        service = service_for(
            transport,
            planning=fast_planning(max_concurrent_requests=1, max_queue_depth=0),
            local_timeout_seconds=30.0,
            escalation_timeout_seconds=1.0,
        )
        task = asyncio.create_task(service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT])))
        await transport.started.wait()
        assert transport.open_calls == 1 and service.snapshot().active == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        after_cancel = (transport.open_calls, service.snapshot().active)
        # The slot and the queue position are free again: a new job is admitted and served.
        follow = await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
        return after_cancel, follow, service.snapshot()

    after_cancel, follow, snapshot = run(scenario())

    assert after_cancel == (0, 0)
    assert follow.failure is None
    assert snapshot.active == 0 and snapshot.rejected == 0


def test_concurrent_merged_vlm_requests_have_strict_state_isolation() -> None:
    gold_a = {"cat_c": "wanted", "hat_c": "excluded"}
    gold_b = {"cat_c": "excluded", "hat_c": "wanted"}

    async def scenario() -> list[tuple[str, MergedStepOutcome]]:
        transport = TransportDouble(
            delay=0.01,
            default={
                "job-a": oracle(gold_a, prompt="prompt for a"),
                "job-b": oracle(gold_b, prompt="prompt for b"),
            },
        )
        service = service_for(
            transport,
            planning=fast_planning(max_concurrent_requests=4, max_queue_depth=16),
            local_timeout_seconds=5.0,
            escalation_timeout_seconds=0.2,
        )
        names = [("job-a" if index % 2 == 0 else "job-b") for index in range(10)]
        outcomes = await asyncio.gather(
            *(service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT], job_id=name)) for name in names)
        )
        assert transport.peak_open <= 4 and transport.open_calls == 0
        return list(zip(names, outcomes, strict=True))

    for name, outcome in run(scenario()):
        gold = gold_a if name == "job-a" else gold_b
        assert outcome.failure is None
        assert outcome.reply is not None
        assert {j.concept_id: j.verdict for j in outcome.reply.judgements} == gold
        assert outcome.prompt == ("prompt for a" if name == "job-a" else "prompt for b")


# ----------------------------------------------------------------------------- QwenMergedTransport


class _Client:
    def __init__(self, failure: QwenClientError | None = None, content: str = "{}") -> None:
        self.failure = failure
        self.content = content
        self.calls: list[dict[str, Any]] = []

    async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
        self.calls.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage=kwargs["stage"],
            content=self.content,
            sha256=hashlib.sha256(self.content.encode()).hexdigest(),
            utf8_bytes=len(self.content),
            response_id=None,
            model=DESCRIPTOR.model_id,
            finish_reason="stop",
        )


class _Lease:
    """Counts enters and exits of the leased client (the planner-stage Qwen lease)."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.entered = 0
        self.exited = 0

    def __call__(self, _deadline: float, _work_deadline: float) -> Any:
        lease = self

        @asynccontextmanager
        async def context() -> Any:
            lease.entered += 1
            try:
                yield lease.client
            finally:
                lease.exited += 1

        return context()


def _qwen_transport(lease: _Lease, timeout: float = 1.0) -> QwenMergedTransport:
    return QwenMergedTransport(
        descriptor=DESCRIPTOR, client_context=lease, request_timeout_seconds=timeout
    )


def _rendered(text: str = GEN_PROMPT, *, mode: Any = "generate", image: Any = None) -> Any:
    request = build_merged_request(
        natural(text),
        (CAT,),
        mode=mode,
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=MergedVlmLimits(8, 600, 160),
        source_image=image,
    )
    return render_merged_request(request)


def _complete(transport: QwenMergedTransport, rendered: Any, *, seconds: float = 1.0) -> Any:
    async def call() -> Any:
        now = asyncio.get_running_loop().time()
        return await transport.complete(
            rendered,
            owner_run_id="job-1",
            attempt=PlannerAttemptKind.NORMAL,
            deadline=now + seconds + 0.1,
            work_deadline=now + seconds,
        )

    return run(call())


def test_the_qwen_transport_sends_text_only_for_a_generation_call_and_releases_the_lease() -> None:
    client = _Client(content='{"ok": true}')
    lease = _Lease(client)

    reply = _complete(_qwen_transport(lease), _rendered())

    assert (reply.content, reply.model_id) == ('{"ok": true}', DESCRIPTOR.model_id)
    assert reply.sha256 == hashlib.sha256(b'{"ok": true}').hexdigest()
    (call,) = client.calls
    assert call["images"] == () and call["stage"] == "merged_vlm_normal"
    assert call["owner_run_id"] == "job-1" and call["response_schema"]["type"] == "object"
    assert (lease.entered, lease.exited) == (1, 1)


def test_the_qwen_transport_attaches_the_source_image_only_for_an_edit_call() -> None:
    data = b"\x89PNG\r\n\x1a\nmerged-transport-image"
    image = PlannerImage(
        image_id="source-image",
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=8,
        height=8,
        data=data,
    )
    client = _Client()

    _complete(_qwen_transport(_Lease(client)), _rendered(mode="edit", image=image))

    (call,) = client.calls
    assert len(call["images"]) == 1 and call["images"][0].label == "SOURCE"
    assert call["images"][0].sha256 == image.sha256


@pytest.mark.parametrize(
    ("code", "outcome", "failure_code"),
    [
        ("invalid_completion", PlannerAttemptOutcome.RESPONSE_FAILURE, "invalid_completion"),
        ("truncated_response", PlannerAttemptOutcome.RESPONSE_FAILURE, "truncated_response"),
        ("deadline_exceeded", PlannerAttemptOutcome.DEADLINE_EXCEEDED, None),
        ("connection_refused", PlannerAttemptOutcome.PROVIDER_FAILURE, "other_qwen_failure"),
    ],
)
def test_the_qwen_transport_maps_a_client_failure_to_a_closed_planner_failure(
    code: str, outcome: PlannerAttemptOutcome, failure_code: str | None
) -> None:
    lease = _Lease(_Client(failure=QwenClientError(code, "redacted")))

    with pytest.raises(PlannerProviderError) as caught:
        _complete(_qwen_transport(lease), _rendered())

    assert caught.value.outcome is outcome
    assert (
        None if caught.value.qwen_failure_code is None else caught.value.qwen_failure_code.value
    ) == failure_code
    assert (lease.entered, lease.exited) == (1, 1)


def test_the_qwen_transport_ends_a_hanging_client_at_the_work_deadline() -> None:
    class Hanging:
        async def request_inline_completion(self, **_kwargs: Any) -> Any:
            await asyncio.sleep(3600)

    lease = _Lease(Hanging())
    started = time.monotonic()

    with pytest.raises(PlannerProviderError) as caught:
        _complete(_qwen_transport(lease, timeout=30.0), _rendered(), seconds=0.1)

    assert time.monotonic() - started < 1.5
    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert (lease.entered, lease.exited) == (1, 1)


def test_the_qwen_transport_releases_the_lease_on_cancellation() -> None:
    class Hanging:
        started = asyncio.Event

        async def request_inline_completion(self, **_kwargs: Any) -> Any:
            await asyncio.sleep(3600)

    async def scenario() -> _Lease:
        lease = _Lease(Hanging())
        transport = _qwen_transport(lease, timeout=30.0)
        now = asyncio.get_running_loop().time()
        task = asyncio.create_task(
            transport.complete(
                _rendered(),
                owner_run_id="job-1",
                attempt=PlannerAttemptKind.NORMAL,
                deadline=now + 31,
                work_deadline=now + 30,
            )
        )
        await asyncio.sleep(0.05)
        assert lease.entered == 1 and lease.exited == 0
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return lease

    lease = run(scenario())

    assert (lease.entered, lease.exited) == (1, 1)


def test_the_qwen_transport_validates_its_timeouts_and_deadline_order() -> None:
    for bad in (0, -1.0, float("inf"), float("nan"), True, "5"):
        with pytest.raises(ValueError, match="request timeout"):
            QwenMergedTransport(
                descriptor=DESCRIPTOR,
                client_context=_Lease(_Client()),
                request_timeout_seconds=bad,  # type: ignore[arg-type]
            )
    transport = _qwen_transport(_Lease(_Client()))

    async def call(deadline: float, work: float) -> Any:
        return await transport.complete(
            _rendered(),
            owner_run_id="job-1",
            attempt=PlannerAttemptKind.NORMAL,
            deadline=deadline,
            work_deadline=work,
        )

    with pytest.raises(ValueError, match="cannot exceed"):
        run(call(1.0, 2.0))
    with pytest.raises(ValueError, match="finite"):
        run(call(float("inf"), 1.0))


# ----------------------------------------------------------------------------- properties

FAILURES = st.sampled_from(
    [
        "outage",
        "defect",
        "hang",
        "stuck",
        *sorted(MALFORMED_CODES),
        "too_large",
    ]
)


def _failure_transport(kind: str) -> TransportDouble:
    if kind == "outage":
        return TransportDouble(default=MergedVlmDouble.outage())
    if kind == "defect":
        return TransportDouble(default=RuntimeError("boom"))
    if kind in {"hang", "stuck"}:
        return TransportDouble(default=kind)
    if kind == "too_large":
        return TransportDouble(default=oracle(GOLD))
    return TransportDouble(default=MergedVlmDouble.malformed(GOLD, kind))  # type: ignore[arg-type]


@settings(max_examples=40, deadline=None)
@given(kind=FAILURES, shortcut=st.booleans(), second_attempt=st.booleans())
def test_any_transport_or_parse_failure_leaves_zero_surviving_references_and_no_trusted_ledger(
    kind: str, shortcut: bool, second_attempt: bool
) -> None:
    transport = _failure_transport(kind)
    planning = fast_planning(max_response_bytes=64 if kind == "too_large" else 65_536)
    service = service_for(
        transport,
        planning=planning,
        local_attempts=2 if second_attempt else 1,
        **FAST,
    )
    # A plan is only unexpected when the structured ledger is trusted, only missing when asked for.
    if kind == "plan_unexpected":
        shortcut = True
    if kind == "plan_missing":
        shortcut = False
    step = (
        step_for(TAG_PROMPT, original=tags(), concepts=[CAT, HAT])
        if shortcut
        else step_for(GEN_PROMPT, concepts=[CAT, HAT])
    )

    outcome = run(service.run(step))

    assert outcome.reply is None and outcome.prompt is None
    assert outcome.failure is not None
    if not shortcut:
        # Asked for the plan: nothing trusted can come out of a failed call.
        assert not outcome.ledger_trusted
    evidence = _evidence(outcome, ["cat_c", "hat_c"])
    assert evidence.status == "unavailable"
    assert not any(row.keep for row in evidence.rows)
    assert {row.drop_code for row in evidence.rows} == {MERGED_VLM_UNAVAILABLE}
    assert transport.open_calls == 0


@settings(max_examples=30, deadline=None)
@given(
    exit_kind=st.sampled_from(
        ["normal", "outage", "defect", "hang", "stuck", "cancel", "malformed"]
    )
)
def test_gpu_lease_strictly_released_under_all_exit_conditions(exit_kind: str) -> None:
    async def scenario() -> None:
        default: Any = {
            "normal": oracle(GOLD),
            "outage": MergedVlmDouble.outage(),
            "defect": RuntimeError("boom"),
            "hang": "hang",
            "stuck": "stuck",
            "cancel": "stuck",
            "malformed": MergedVlmDouble.malformed(GOLD, "not_json"),
        }[exit_kind]
        transport = TransportDouble(default=default)
        service = service_for(
            transport,
            planning=fast_planning(max_concurrent_requests=1, max_queue_depth=0),
            **FAST,
        )
        task = asyncio.create_task(service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT])))
        if exit_kind == "cancel":
            await transport.started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await task
        assert transport.open_calls == 0
        assert service.snapshot().active == 0
        # The slot is free: the same service admits and serves another job.
        follow = TransportDouble(default=oracle(GOLD))
        service._transport = follow  # type: ignore[assignment]
        again = await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
        assert again.failure is None

    run(scenario())
