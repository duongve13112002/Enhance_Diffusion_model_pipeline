"""CPU-only contract tests for the Qwen requirement-provider adapter."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any, cast

import pytest

from image_correction import qwen_requirement_provider as provider_module
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import (
    AsyncManagedQwenClientPool,
    AsyncQwenClient,
    OwnedRawResponse,
    QwenClientConfig,
    QwenClientError,
)
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.module_view import ModuleView

_IMAGE = b"\x89PNG\r\n\x1a\nqwen-requirement-provider-image"
_CONTENT = '{"stage":"requirement_planning"}'


def _invocation() -> RequirementPlanningInvocation:
    return RequirementPlanningInvocation(
        edit_instruction=False,
        request_id="provider-request",
        allow_cloud=False,
        original_prompt=build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content="A red fox.",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        source_image=PlannerImage(
            image_id="source-image",
            sha256=hashlib.sha256(_IMAGE).hexdigest(),
            media_type="image/png",
            width=32,
            height=24,
            data=_IMAGE,
        ),
    )


def _prompt(
    *, stage: str = "requirement_planning", include_source: bool = True
) -> RenderedPlannerPrompt:
    return RenderedPlannerPrompt(
        stage=stage,
        system_text="Return the requirement contract.",
        user_text="Treat the attached bytes as SOURCE.",
        response_schema={"type": "object"},
        prompt_revision="test-revision",
        sha256="a" * 64,
        include_source_image=include_source,
    )


def _descriptor() -> PlannerProviderDescriptor:
    return PlannerProviderDescriptor(
        provider_id="qwen-requirement-provider",
        provider_kind=PlannerProviderKind.LOCAL,
        model_id="qwen35-test",
        deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
        production_eligible=True,
        structured_repair=False,
        cloud_first=False,
        local_runtime=True,
    )


class _Client:
    def __init__(self, failure: QwenClientError | None = None) -> None:
        self.failure = failure
        self.calls: list[dict[str, Any]] = []

    async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
        self.calls.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage=kwargs["stage"],
            content=_CONTENT,
            sha256=hashlib.sha256(_CONTENT.encode()).hexdigest(),
            utf8_bytes=len(_CONTENT),
            response_id="fixture-response",
            model="qwen35-test",
            finish_reason="stop",
        )


def _provider(client: _Client) -> QwenRequirementPlannerProvider:
    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, client)

    return QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
    )


@pytest.mark.parametrize(
    ("request_timeout", "cleanup_reserve"),
    [(0.0, 0.0), (1.0, -0.1), (float("inf"), 0.0)],
)
def test_qwen_provider_rejects_invalid_deadline_inputs(
    request_timeout: float,
    cleanup_reserve: float,
) -> None:
    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, _Client())

    with pytest.raises(ValueError, match="Qwen planner"):
        QwenRequirementPlannerProvider(
            descriptor=_descriptor(),
            client_context=context,
            request_timeout_seconds=request_timeout,
            cleanup_reserve_seconds=cleanup_reserve,
        )


@pytest.mark.asyncio
async def test_qwen_provider_forwards_exact_source_and_attempt_identity() -> None:
    client = _Client()

    completion = await _provider(client).complete(
        invocation=_invocation(),
        prompt=_prompt(),
        attempt=PlannerAttemptKind.REEVALUATION,
    )

    assert completion.provider_id == "qwen-requirement-provider"
    assert completion.model_id == "qwen35-test"
    assert completion.content == _CONTENT
    call = client.calls[0]
    assert call["owner_run_id"] == "provider-request"
    assert call["stage"] == "requirement_reevaluation"
    assert call["response_schema"] == {"type": "object"}
    assert len(call["images"]) == 1
    attachment = call["images"][0]
    assert attachment.image_id == "source-image"
    assert attachment.sha256 == hashlib.sha256(_IMAGE).hexdigest()
    assert attachment.data == _IMAGE


@pytest.mark.asyncio
async def test_qwen_provider_forwards_same_projected_schema_as_prompt() -> None:
    client = _Client()
    invocation = _invocation()
    prompt = render_requirement_planner_prompt(
        invocation,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
        max_atomic_excerpt_units=4,
    )

    await _provider(client).complete(
        invocation=invocation,
        prompt=prompt,
        attempt=PlannerAttemptKind.NORMAL,
    )

    assert client.calls[0]["response_schema"] == prompt.response_schema
    assert client.calls[0]["response_schema"]["properties"]["contract_version"]["const"] == "3"


@pytest.mark.asyncio
async def test_qwen_provider_reserves_cleanup_from_absolute_deadline() -> None:
    client = _Client()

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, client)

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=10.0,
        cleanup_reserve_seconds=0.05,
    )
    deadline = asyncio.get_running_loop().time() + 0.2

    await provider.complete(
        invocation=_invocation(),
        prompt=_prompt(),
        attempt=PlannerAttemptKind.NORMAL,
        deadline=deadline,
    )

    assert 0 < client.calls[0]["timeout_seconds"] <= 0.151


@pytest.mark.asyncio
async def test_qwen_provider_rejects_a_prompt_for_another_stage() -> None:
    client = _Client()

    with pytest.raises(ValueError, match="stage is invalid"):
        await _provider(client).complete(
            invocation=_invocation(),
            prompt=_prompt(stage="schema_repair", include_source=True),
            attempt=PlannerAttemptKind.NORMAL,
        )

    assert client.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("include_source", [True, False])
async def test_qwen_provider_sends_source_only_when_the_prompt_includes_it(
    include_source: bool,
) -> None:
    client = _Client()

    await _provider(client).complete(
        invocation=_invocation(),
        prompt=_prompt(stage="requirement_planning", include_source=include_source),
        attempt=PlannerAttemptKind.NORMAL,
    )

    assert len(client.calls[0]["images"]) == int(include_source)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "expected", "expected_code"),
    [
        ("deadline_exceeded", PlannerAttemptOutcome.DEADLINE_EXCEEDED, None),
        (
            "invalid_completion",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.INVALID_COMPLETION,
        ),
        (
            "truncated_response",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        ),
        (
            "unsupported_finish_state",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
        ),
        (
            "response_too_large",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
        ),
        (
            "model_mismatch",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.MODEL_MISMATCH,
        ),
        (
            "service_unavailable",
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerQwenFailureCode.SERVICE_UNAVAILABLE,
        ),
        (
            "transport_failure PRIVATE_SENTINEL",
            PlannerAttemptOutcome.PROVIDER_FAILURE,
            PlannerQwenFailureCode.OTHER_QWEN_FAILURE,
        ),
    ],
)
async def test_qwen_provider_maps_redacted_failures_and_retains_last_digest(
    code: str,
    expected: PlannerAttemptOutcome,
    expected_code: PlannerQwenFailureCode | None,
) -> None:
    raw = cast(object, type("Raw", (), {"sha256": "b" * 64})())
    client = _Client(QwenClientError(code, "redacted fixture failure", raw_responses=(raw,)))

    with pytest.raises(PlannerProviderError) as caught:
        await _provider(client).complete(
            invocation=_invocation(),
            prompt=_prompt(),
            attempt=PlannerAttemptKind.REPAIR,
        )

    assert caught.value.outcome is expected
    assert caught.value.qwen_failure_code is expected_code
    assert caught.value.response_sha256 == "b" * 64
    assert isinstance(caught.value.__cause__, QwenClientError)


@pytest.mark.asyncio
async def test_qwen_provider_failure_without_raw_response_has_no_digest() -> None:
    client = _Client(QwenClientError("connection_failed", "redacted fixture failure"))

    with pytest.raises(PlannerProviderError) as caught:
        await _provider(client).complete(
            invocation=_invocation(),
            prompt=_prompt(),
            attempt=PlannerAttemptKind.NORMAL,
        )

    assert caught.value.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert caught.value.response_sha256 is None
    assert caught.value.qwen_failure_code is PlannerQwenFailureCode.OTHER_QWEN_FAILURE


@pytest.mark.asyncio
async def test_parallel_qwen_failure_codes_are_fixed_private_and_request_isolated(
    project_tmp,
) -> None:
    class RoutingClient(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            code = (
                "truncated_response"
                if kwargs["owner_run_id"] == "first-request"
                else "unknown PRIVATE_CODE_SENTINEL"
            )
            raise QwenClientError(code, "PRIVATE_ERROR_BODY_SENTINEL")

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, RoutingClient())

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
    )
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=provider,
        max_concurrency=2,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    before = tuple(project_tmp.iterdir())

    first, second = await asyncio.gather(
        service.plan(_invocation().model_copy(update={"request_id": "first-request"})),
        service.plan(_invocation().model_copy(update={"request_id": "second-request"})),
    )

    assert [item.qwen_failure_code for item in first.ledger.planner_attempts] == [
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
    ]
    assert [item.qwen_failure_code for item in second.ledger.planner_attempts] == [
        PlannerQwenFailureCode.OTHER_QWEN_FAILURE,
    ]
    assert all(
        item.response_sha256 is None
        for result in (first, second)
        for item in result.ledger.planner_attempts
    )
    for result in (first, second):
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
        assert "PRIVATE_CODE_SENTINEL" not in result.model_dump_json()
        assert "PRIVATE_ERROR_BODY_SENTINEL" not in result.model_dump_json()
    assert tuple(project_tmp.iterdir()) == before


@pytest.mark.asyncio
async def test_qwen_provider_cancellation_waits_for_owned_client_context_exit() -> None:
    entered = asyncio.Event()
    exited = asyncio.Event()

    class BlockingClient(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("cancelled request must not complete")

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        try:
            yield cast(AsyncQwenClient, BlockingClient())
        finally:
            exited.set()

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
    )
    task = asyncio.create_task(
        provider.complete(
            invocation=_invocation(),
            prompt=_prompt(),
            attempt=PlannerAttemptKind.NORMAL,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=1.0)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=0.1)

    assert exited.is_set()


@pytest.mark.asyncio
async def test_qwen_provider_enforces_work_cutoff_when_client_ignores_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exited = asyncio.Event()
    cancelled = asyncio.Event()
    deadlines: list[float | None] = []
    real_timeout_at = asyncio.timeout_at

    def timeout_at(deadline: float | None) -> asyncio.Timeout:
        deadlines.append(deadline)
        return real_timeout_at(deadline)

    monkeypatch.setattr(provider_module, "asyncio", ModuleView(asyncio, timeout_at=timeout_at))

    class IgnoringClient(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
            raise AssertionError("local work cutoff must cancel the ignored transport timeout")

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        try:
            yield cast(AsyncQwenClient, IgnoringClient())
        finally:
            exited.set()

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
        cleanup_reserve_seconds=0.04,
    )
    loop = asyncio.get_running_loop()
    invocation = _invocation()
    prompt = _prompt()
    started = loop.time()

    work_deadline = started + 0.1
    # Test-only watchdog bounds a missing cutoff; direct deadline identity and
    # transport cancellation assertions distinguish work from cleanup authority.
    async with asyncio.timeout(2.0):
        with pytest.raises(PlannerProviderError) as caught:
            await provider.complete(
                invocation=invocation,
                prompt=prompt,
                attempt=PlannerAttemptKind.NORMAL,
                deadline=started + 1.0,
                work_deadline=work_deadline,
            )

    assert caught.value.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert exited.is_set()
    assert cancelled.is_set()
    assert deadlines == [work_deadline]


@pytest.mark.asyncio
async def test_managed_startup_failure_becomes_redacted_review_evidence() -> None:
    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        raise QwenServiceError("simulated readiness detail")
        yield cast(AsyncQwenClient, _Client())

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
    )
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=provider,
        timeout_seconds=0.05,
        cleanup_timeout_seconds=0.01,
        primary_repair_attempts=0,
        max_attempts=4,
    )

    result = await service.plan(_invocation())

    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.fallback_used is False
    assert [item.outcome for item in result.ledger.planner_attempts] == [
        PlannerAttemptOutcome.PROVIDER_FAILURE
    ]
    assert result.ledger.planner_attempts[0].qwen_failure_code is None
    assert "simulated readiness detail" not in str(result)


@pytest.mark.asyncio
async def test_planner_deadline_cancels_qwen_and_exits_context_before_returning() -> None:
    entered = asyncio.Event()
    exited = asyncio.Event()

    class SlowClient(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("the planner must cancel the blocked Qwen request")

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        try:
            yield cast(AsyncQwenClient, SlowClient())
        finally:
            exited.set()

    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=context,
        request_timeout_seconds=1.0,
    )
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=provider,
        timeout_seconds=0.5,
        cleanup_timeout_seconds=0.2,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planner_started_at = asyncio.get_running_loop().time()
    task = asyncio.create_task(service.plan(_invocation()))
    await asyncio.wait_for(entered.wait(), timeout=5.0)
    result = await asyncio.wait_for(task, timeout=5.0)
    # The fixed slack covers event-loop scheduling and result assembly on CI.
    assert asyncio.get_running_loop().time() - planner_started_at <= 0.5 + 0.25

    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert (
        "planner_deadline_exceeded" in {item.code for item in result.ledger.diagnostics}
        or result.ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    )
    assert exited.is_set()


@pytest.mark.asyncio
async def test_managed_start_request_and_release_fit_absolute_deadline(
    project_root,
) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    released = asyncio.Event()
    transports: list[Any] = []

    class Supervisor:
        base_url = "http://127.0.0.1:8083/v1"

    class Pool:
        maximum_stop_seconds = 0.04

        @contextmanager
        def lease(
            self,
            *,
            deadline: float,
            shutdown_deadline: float,
            cancel_event: Any,
        ):
            assert time.monotonic() < deadline
            assert deadline < shutdown_deadline
            assert not cancel_event.is_set()
            time.sleep(0.01)
            try:
                yield Supervisor()
            finally:
                time.sleep(0.015)
                released.set()

    class DeadlineTransport:
        def __init__(self) -> None:
            self.closed = False

        async def create_completion(self, **kwargs: Any) -> Any:
            await asyncio.sleep(kwargs["timeout_seconds"])
            raise TimeoutError("simulated configured transport deadline")

        async def close(self) -> None:
            self.closed = True

    @asynccontextmanager
    async def build(config: QwenClientConfig) -> AsyncIterator[AsyncQwenClient]:
        transport = DeadlineTransport()
        transports.append(transport)
        async with AsyncQwenClient(
            project_root=project_root,
            config=config,
            transport=transport,
        ) as client:
            yield client

    clients = AsyncManagedQwenClientPool(
        resolved,
        pool=Pool(),  # type: ignore[arg-type]
        stage="planner",
        client_context_builder=build,
    )
    provider = QwenRequirementPlannerProvider(
        descriptor=_descriptor(),
        client_context=clients.lease,
        request_timeout_seconds=1.0,
        cleanup_reserve_seconds=0.25,
    )
    service = make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=provider,
        timeout_seconds=0.6,
        cleanup_timeout_seconds=0.25,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    started = time.monotonic()

    result = await service.plan(_invocation())
    elapsed = time.monotonic() - started

    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert elapsed < 0.6
    assert released.is_set()
    assert transports and transports[0].closed
