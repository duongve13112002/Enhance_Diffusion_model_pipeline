"""No-network contract tests for the bounded OpenAI Embeddings client."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import traceback
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import openai
import pytest
from pydantic import ValidationError

from image_correction import openai_embeddings as embedding_module
from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    EmbeddingProbeEvidence,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingConfig,
    OpenAIEmbeddingError,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES

SECRET = "unit-test-secret-never-expose"


def config(**overrides: Any) -> OpenAIEmbeddingConfig:
    values: dict[str, Any] = {
        "protocol": "openai_embeddings",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/embeddings",
        "base_url": "https://embeddings.internal.example:8443/v1",
        "model": "reviewed-embedding-model",
        "dimensions": 3,
        "encoding_format": "float",
        "max_batch_size": 4,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 0.5,
        "max_input_characters": 64,
        "max_response_bytes": 4_096,
        "transport_retries": 0,
        "backend_extension_policy": "forbid",
    }
    values.update(overrides)
    return OpenAIEmbeddingConfig.model_validate(values)


def response(
    *,
    model: str = "reviewed-embedding-model",
    indexes: tuple[int, ...] = (0, 1),
    vectors: tuple[tuple[object, ...], ...] = ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0)),
    **extra: object,
) -> dict[str, object]:
    return {
        "object": "list",
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": list(vector)}
            for index, vector in zip(indexes, vectors, strict=False)
        ],
        **extra,
    }


class FakeTransport:
    def __init__(
        self,
        result: object | None = None,
        *,
        failure: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.result = result or response()
        self.failure = failure
        self.delay = delay
        self.calls: list[dict[str, object]] = []
        self.active = 0
        self.peak_active = 0
        self.closed = 0

    async def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        self.active += 1
        self.peak_active = max(self.peak_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.failure is not None:
                raise self.failure
            return self.result
        finally:
            self.active -= 1

    async def close(self) -> None:
        self.closed += 1


class FakeSyncTransport:
    def __init__(self, *, delay: float = 0.0, failure: Exception | None = None) -> None:
        self.delay = delay
        self.failure = failure
        self.calls: list[dict[str, object]] = []
        self.active = 0
        self.peak_active = 0
        self.closed = 0
        self.lock = threading.Lock()

    def create_embeddings(self, **kwargs: Any) -> object:
        with self.lock:
            self.calls.append(kwargs)
            self.active += 1
            self.peak_active = max(self.peak_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            if self.failure is not None:
                raise self.failure
            return response()
        finally:
            with self.lock:
                self.active -= 1

    def close(self) -> None:
        self.closed += 1


def client(
    transport: FakeTransport,
    *,
    settings: OpenAIEmbeddingConfig | None = None,
) -> AsyncOpenAIEmbeddingClient:
    return AsyncOpenAIEmbeddingClient(settings or config(), lambda: SECRET, transport=transport)


def test_configuration_is_explicit_strict_and_rejects_unsafe_policy() -> None:
    with pytest.raises(ValidationError):
        OpenAIEmbeddingConfig.model_validate({})
    with pytest.raises(ValidationError):
        config(base_url="http://remote.example:8080/v1")
    for invalid_retries in (-1, 1.0, True, "1", None):
        with pytest.raises(ValidationError):
            config(transport_retries=invalid_retries)
    with pytest.raises(ValidationError):
        config(backend_extension_policy="allow")
    with pytest.raises(ValidationError):
        config(dimensions=True)
    with pytest.raises(ValidationError):
        config(max_concurrent_requests=1)

    overridden = config(
        dimensions=None,
        max_batch_size=3,
        max_concurrent_requests=3,
        request_timeout_seconds=1.25,
        max_input_characters=101,
        max_response_bytes=8_192,
    )
    assert overridden.dimensions is None
    assert config(transport_retries=3).transport_retries == 3
    assert overridden.max_batch_size == overridden.max_concurrent_requests == 3
    assert overridden.request_timeout_seconds == 1.25

    for invalid in (
        {"model": ""},
        {"model": " leading"},
        {"model": "bad\tmodel"},
        {"model": "bad\x1fmodel"},
        {"model": "bad\x7fmodel"},
        {"dimensions": 0},
        {"max_batch_size": 0},
        {"max_concurrent_requests": 0},
        {"request_timeout_seconds": float("nan")},
    ):
        with pytest.raises(ValidationError):
            config(**invalid)
    with pytest.raises(ValidationError):
        EmbeddingProbeEvidence.model_validate(
            {
                "probe_revision": "openai_embeddings_probe_v2",
                "protocol": "openai_embeddings",
                "protocol_revision": "openai-3.13.0",
                "endpoint_route": "/embeddings",
                "base_url": "https://embeddings.internal.example:8443/v1",
                "model": "reviewed-embedding-model",
                "backend_revision": "backend-2026-09",
                "dimensions": 3,
                "encoding_format": "float",
                "observed_batch_size": 1,
                "response_sha256": "not-a-digest",
            }
        )

    valid_probe = {
        "probe_revision": "openai_embeddings_probe_v2",
        "protocol": "openai_embeddings",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/embeddings",
        "base_url": "https://embeddings.internal.example:8443/v1",
        "model": "reviewed-embedding-model",
        "backend_revision": "backend-2026-09",
        "dimensions": 3,
        "encoding_format": "float",
        "observed_batch_size": 1,
        "response_sha256": "a" * 64,
    }
    for update in (
        {"probe_revision": "openai_embeddings_probe_v1"},
        {"base_url": "not-a-url"},
        {"model": ""},
        {"backend_revision": ""},
        {"dimensions": -1},
        {"observed_batch_size": 0},
    ):
        with pytest.raises(ValidationError):
            EmbeddingProbeEvidence.model_validate({**valid_probe, **update})


def test_constructor_rejects_non_contract_inputs() -> None:
    with pytest.raises(TypeError):
        AsyncOpenAIEmbeddingClient(object(), lambda: SECRET)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        AsyncOpenAIEmbeddingClient(config(), None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_valid_batch_is_ordered_and_probe_binds_observed_identity() -> None:
    transport = FakeTransport()
    instance = client(transport)

    result = await instance.embed(("first", "second"))
    evidence = await instance.probe(("first", "second"), backend_revision="backend-2026-09")

    assert result.model == "reviewed-embedding-model"
    assert result.dimensions == 3
    assert result.vectors == ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))
    assert evidence.base_url == "https://embeddings.internal.example:8443/v1"
    assert evidence.model == result.model and evidence.dimensions == result.dimensions
    assert evidence.backend_revision == "backend-2026-09"
    assert evidence.observed_batch_size == 2
    assert evidence.response_sha256 == result.response_sha256
    assert transport.calls[0] == {
        "input_texts": ("first", "second"),
        "model": "reviewed-embedding-model",
        "dimensions": 3,
        "encoding_format": "float",
        "timeout_seconds": 0.5,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("indexes", "vectors"),
    [
        ((0, 0), ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))),
        ((0,), ((1.0, 2.0, 3.0),)),
        ((0, 2), ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))),
        ((1, 0), ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))),
        ((0, True), ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))),
    ],
)
async def test_duplicate_missing_out_of_range_reversed_and_bool_indexes_fail(
    indexes: tuple[int, ...],
    vectors: tuple[tuple[object, ...], ...],
) -> None:
    instance = client(FakeTransport(response(indexes=indexes, vectors=vectors)))
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.embed(("first", "second"))
    assert caught.value.code in {"embedding_count_mismatch", "embedding_index_mismatch"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vectors", "code"),
    [
        (((1.0, 2.0), (4.0, 5.0, 6.0)), "embedding_dimension_mismatch"),
        (((1.0, float("nan"), 3.0), (4.0, 5.0, 6.0)), "embedding_vector_non_finite"),
        (((1.0, float("inf"), 3.0), (4.0, 5.0, 6.0)), "embedding_vector_non_finite"),
        (((1.0, True, 3.0), (4.0, 5.0, 6.0)), "embedding_vector_invalid"),
        (((1.0, "2", 3.0), (4.0, 5.0, 6.0)), "embedding_vector_invalid"),
        (((), (4.0, 5.0, 6.0)), "embedding_vector_invalid"),
    ],
)
async def test_malformed_non_finite_and_inconsistent_vectors_fail_precisely(
    vectors: tuple[tuple[object, ...], ...],
    code: str,
) -> None:
    instance = client(FakeTransport(response(vectors=vectors)))
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.embed(("first", "second"))
    assert caught.value.code == code


@pytest.mark.asyncio
async def test_unconfigured_dimensions_are_inferred_but_must_remain_consistent() -> None:
    settings = config(dimensions=None)
    valid = client(FakeTransport(response()), settings=settings)
    assert (await valid.embed(("first", "second"))).dimensions == 3

    invalid = client(
        FakeTransport(response(vectors=((1.0, 2.0), (4.0, 5.0, 6.0)))),
        settings=settings,
    )
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await invalid.embed(("first", "second"))
    assert caught.value.code == "embedding_dimension_mismatch"


@pytest.mark.asyncio
async def test_model_object_count_and_response_size_mismatches_fail() -> None:
    cases = (
        (response(model="other-model"), "embedding_model_mismatch"),
        ({**response(), "object": "not-list"}, "embedding_response_invalid"),
        (
            response(indexes=(0,), vectors=((1.0, 2.0, 3.0),)),
            "embedding_count_mismatch",
        ),
        (
            response(padding="x" * 5_000),
            "embedding_response_too_large",
        ),
    )
    for provider_response, code in cases:
        instance = client(FakeTransport(provider_response))
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await instance.embed(("first", "second"))
        assert caught.value.code == code

    invalid_item = response()
    invalid_item["data"][0]["object"] = "wrong"  # type: ignore[index]
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client(FakeTransport(invalid_item)).embed(("first", "second"))
    assert caught.value.code == "embedding_response_invalid"


@pytest.mark.asyncio
async def test_typed_response_and_unserializable_response_paths() -> None:
    class TypedResponse:
        def __init__(self) -> None:
            self.object = "list"
            self.model = "reviewed-embedding-model"
            self.data = [
                SimpleNamespace(object="embedding", index=0, embedding=[1.0, 2.0, 3.0]),
                SimpleNamespace(object="embedding", index=1, embedding=[4.0, 5.0, 6.0]),
            ]

        def model_dump_json(self) -> str:
            return '{"object":"list","model":"reviewed-embedding-model","data":[]}'

    typed = await client(FakeTransport(TypedResponse())).embed(("first", "second"))
    assert typed.dimensions == 3

    malformed = SimpleNamespace(
        object="list",
        model="reviewed-embedding-model",
        data=[SimpleNamespace(object="embedding", index=0, embedding={object()})],
    )
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client(FakeTransport(malformed)).embed(("first", "second"))
    assert caught.value.code == "embedding_response_invalid"


@pytest.mark.asyncio
async def test_input_type_batch_and_character_bounds_fail_before_transport() -> None:
    transport = FakeTransport()
    instance = client(transport)
    inputs: tuple[object, str] = (None, "valid")
    cases: tuple[tuple[object, str], ...] = (
        ("not-a-sequence", "TypeError"),
        ((item for item in ("one", "two")), "TypeError"),
        ((), "embedding_batch_size_invalid"),
        (("a", "b", "c", "d", "e"), "embedding_batch_size_invalid"),
        (("",), "embedding_input_invalid"),
        (inputs, "embedding_input_invalid"),
        (("x" * 65,), "embedding_input_too_large"),
    )
    for values, code in cases:
        if code == "TypeError":
            with pytest.raises(TypeError):
                await instance.embed(values)  # type: ignore[arg-type]
        else:
            with pytest.raises(OpenAIEmbeddingError) as caught:
                await instance.embed(values)  # type: ignore[arg-type]
            assert caught.value.code == code
    assert not transport.calls


@pytest.mark.asyncio
async def test_provider_exception_and_timeout_are_redacted_and_not_retried() -> None:
    failed_transport = FakeTransport(failure=RuntimeError(SECRET))
    failed = client(failed_transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await failed.embed(("first", "second"))
    assert caught.value.code == "embedding_request_failed"
    assert SECRET not in str(caught.value) and SECRET not in repr(failed)
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))
    assert len(failed_transport.calls) == 1

    timeout_transport = FakeTransport(failure=TimeoutError(SECRET))
    timed = client(timeout_transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await timed.embed(("first", "second"))
    assert caught.value.code == "embedding_timeout"
    assert SECRET not in str(caught.value)
    assert len(timeout_transport.calls) == 1


@pytest.mark.asyncio
async def test_huge_integer_vector_is_a_bounded_protocol_failure() -> None:
    transport = FakeTransport(response(vectors=((10**400, 2.0, 3.0), (4.0, 5.0, 6.0))))

    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client(transport).embed(("first", "second"))

    assert caught.value.code == "embedding_vector_invalid"


@pytest.mark.asyncio
async def test_dynamic_dimensions_have_no_source_ceiling_beyond_the_response_bound() -> None:
    # R3-CEILING-SWEEP removed the 65_536 dimension ceiling (decision 315): a dynamic-dimension
    # vector is limited by the profile's response size, not by a constant.
    long_vector = tuple(0.0 for _ in range(65_537))
    settings = config(dimensions=None, max_response_bytes=1_000_000)
    transport = FakeTransport(response(indexes=(0,), vectors=(long_vector,)))

    result = await client(transport, settings=settings).embed(("one",))

    assert result.vectors == (long_vector,)


@pytest.mark.asyncio
async def test_unbounded_typed_response_iterable_is_rejected_without_iteration() -> None:
    class Response:
        object = "list"
        model = "reviewed-embedding-model"
        data = (item for item in ())

    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client(FakeTransport(Response())).embed(("one", "two"))

    assert caught.value.code == "embedding_response_invalid"


@pytest.mark.asyncio
@pytest.mark.parametrize("infinite", [False, True])
async def test_lying_or_infinite_sequence_cannot_bypass_batch_bound(infinite: bool) -> None:
    class AdversarialSequence(Sequence[str]):
        def __len__(self) -> int:
            return 1

        def __getitem__(self, index: int) -> str:
            if not infinite and index >= 3:
                raise IndexError
            return f"item-{index}"

    transport = FakeTransport()
    instance = client(transport, settings=config(max_batch_size=2))

    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.embed(AdversarialSequence())

    assert caught.value.code == "embedding_batch_size_invalid"
    assert not transport.calls
    await instance.close()


@pytest.mark.asyncio
async def test_cancelled_close_continues_one_shared_transport_shutdown() -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class SlowCloseTransport(FakeTransport):
        async def close(self) -> None:
            started.set()
            await release.wait()
            self.closed += 1

    transport = SlowCloseTransport()
    instance = client(transport)
    closing = asyncio.create_task(instance.close())
    await started.wait()
    closing.cancel()
    await asyncio.sleep(0.01)
    assert not closing.done()
    with pytest.raises(asyncio.CancelledError):
        release.set()
        await closing
    await instance.close()
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_async_close_redacts_failure_and_retries_cleanup() -> None:
    class FlakyCloseTransport(FakeTransport):
        def __init__(self) -> None:
            super().__init__()
            self.close_attempts = 0

        async def close(self) -> None:
            self.close_attempts += 1
            if self.close_attempts == 1:
                raise RuntimeError(SECRET)
            self.closed += 1

    transport = FlakyCloseTransport()
    instance = client(transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.close()
    assert caught.value.code == "embedding_close_failed"
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))

    await instance.close()
    assert transport.close_attempts == 2
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_two_requests_overlap_and_concurrency_bound_is_enforced() -> None:
    transport = FakeTransport(delay=0.05)
    instance = client(transport)

    results = await asyncio.gather(
        instance.embed(("one", "two")),
        instance.embed(("three", "four")),
        instance.embed(("five", "six")),
        instance.embed(("seven", "eight")),
        return_exceptions=True,
    )

    assert sum(isinstance(item, EmbeddingBatchResult) for item in results) == 2
    assert (
        sum(
            isinstance(item, OpenAIEmbeddingError) and item.code == "embedding_overloaded"
            for item in results
        )
        == 2
    )
    assert transport.peak_active == 2
    assert len(transport.calls) == 2


@pytest.mark.asyncio
async def test_cancellation_releases_capacity_and_close_is_idempotent() -> None:
    transport = FakeTransport(delay=0.2)
    instance = client(transport)
    task = asyncio.create_task(instance.embed(("first", "second")))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    transport.delay = 0.0
    assert (await instance.embed(("first", "second"))).dimensions == 3
    await instance.close()
    await instance.close()
    assert transport.closed == 1
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.embed(("first", "second"))
    assert caught.value.code == "embedding_client_closed"


@pytest.mark.asyncio
async def test_close_waits_for_active_request_and_rejects_queued_request() -> None:
    transport = FakeTransport(delay=0.05)
    instance = client(transport)
    active = [
        asyncio.create_task(instance.embed(("first", "second"))),
        asyncio.create_task(instance.embed(("third", "fourth"))),
    ]
    await asyncio.sleep(0.01)
    with pytest.raises(OpenAIEmbeddingError) as overloaded:
        await instance.embed(("fifth", "sixth"))
    assert overloaded.value.code == "embedding_overloaded"
    closing = asyncio.create_task(instance.close())

    assert all(result.dimensions == 3 for result in await asyncio.gather(*active))
    await closing
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_async_context_manager_closes_transport() -> None:
    transport = FakeTransport()
    async with client(transport) as instance:
        assert (await instance.embed(("first", "second"))).dimensions == 3
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_official_transport_loads_credential_once_and_uses_exact_supported_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instances: list[Any] = []
    calls: list[dict[str, Any]] = []
    credential_reads = 0

    class Embeddings:
        def __init__(self, owner: Any) -> None:
            self.owner = owner

        async def create(self, **kwargs: Any) -> object:
            calls.append(kwargs)
            assert self.owner.arguments["api_key"] == SECRET
            return response()

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.embeddings = Embeddings(self)
            self.closed = False
            instances.append(self)

        async def close(self) -> None:
            self.closed = True

    def credential() -> str:
        nonlocal credential_reads
        credential_reads += 1
        return SECRET

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultAsyncHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = embedding_module._OfficialAsyncEmbeddingTransport(config(), credential)
    assert credential_reads == 1
    await transport.create_embeddings(
        input_texts=("first", "second"),
        model="reviewed-embedding-model",
        dimensions=3,
        encoding_format="float",
        timeout_seconds=0.5,
    )
    await transport.close()

    assert credential_reads == 1
    assert instances[0].arguments["max_retries"] == 0
    assert instances[0].arguments["http_client"].arguments == {
        "follow_redirects": False,
        "trust_env": False,
        # Default trust store; a configured CA bundle passes a verifying context.
        "verify": True,
    }
    assert calls == [
        {
            "input": ["first", "second"],
            "model": "reviewed-embedding-model",
            "dimensions": 3,
            "encoding_format": "float",
            "timeout": 0.5,
        }
    ]
    assert "extra_body" not in calls[0]
    assert instances[0].closed


def test_official_async_transport_redacts_eager_credential_load_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    def credential() -> str:
        raise RuntimeError(SECRET)

    with pytest.raises(ValueError, match="could not load") as caught:
        embedding_module._OfficialAsyncEmbeddingTransport(config(), credential)
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))


@pytest.mark.asyncio
async def test_async_deadline_and_overload_cover_transport_and_preflight_order() -> None:
    request_transport = FakeTransport(delay=0.2)
    instance = client(
        request_transport,
        settings=config(request_timeout_seconds=0.02),
    )
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await instance.embed(("first", "second"))
    assert caught.value.code == "embedding_timeout"

    overlap_transport = FakeTransport(delay=0.05)
    overlap = client(overlap_transport)
    active = tuple(asyncio.create_task(overlap.embed(("first", "second"))) for _ in range(2))
    await asyncio.sleep(0.01)
    with pytest.raises(OpenAIEmbeddingError) as overloaded:
        await overlap.embed(object())  # type: ignore[arg-type]
    assert overloaded.value.code == "embedding_overloaded"
    await asyncio.gather(*active)
    await instance.close()
    await overlap.close()


@pytest.mark.asyncio
async def test_async_deadline_returns_while_cancel_suppressing_transport_remains_owned() -> None:
    class StubbornTransport(FakeTransport):
        async def create_embeddings(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                await asyncio.sleep(0.12)
            return response()

    transport = StubbornTransport()
    instance = client(transport, settings=config(request_timeout_seconds=0.02))
    started = time.monotonic()
    results = await asyncio.gather(
        instance.embed(("first", "second")),
        instance.embed(("third", "fourth")),
        return_exceptions=True,
    )
    assert all(
        isinstance(result, OpenAIEmbeddingError) and result.code == "embedding_timeout"
        for result in results
    )
    assert time.monotonic() - started < 0.1
    with pytest.raises(OpenAIEmbeddingError) as overloaded:
        await instance.embed(("first", "second"))
    assert overloaded.value.code == "embedding_overloaded"

    closing = asyncio.create_task(instance.close())
    await asyncio.sleep(0.02)
    assert not closing.done()
    await closing
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_repeated_close_cancellation_never_abandons_owned_transport() -> None:
    release = asyncio.Event()
    transport_finished = asyncio.Event()

    class ReleaseControlledTransport(FakeTransport):
        async def create_embeddings(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release.wait()
            transport_finished.set()
            return response()

    transport = ReleaseControlledTransport()
    instance = client(transport, settings=config(request_timeout_seconds=0.02))
    with pytest.raises(OpenAIEmbeddingError) as request_error:
        await instance.embed(("first", "second"))
    assert request_error.value.code == "embedding_timeout"

    closing = asyncio.create_task(instance.close())
    await asyncio.sleep(0.01)
    closing.cancel()
    await asyncio.sleep(0)
    closing.cancel()
    await asyncio.sleep(0.01)
    assert not closing.done()
    assert not transport_finished.is_set()

    release.set()
    with pytest.raises(asyncio.CancelledError):
        await closing
    assert transport_finished.is_set()
    assert not instance._detached_operations
    assert instance._close_task is not None and instance._close_task.done()
    assert transport.closed == 1


@pytest.mark.asyncio
async def test_cancelled_async_preflight_remains_owned_until_ephemeral_worker_exits() -> None:
    started = threading.Event()
    release = threading.Event()

    class BlockingSequence(Sequence[str]):
        def __len__(self) -> int:
            return 2

        def __getitem__(self, index: int) -> str:
            if index == 0:
                started.set()
                assert release.wait(timeout=1.0)
            if index >= 2:
                raise IndexError
            return f"item-{index}"

    transport = FakeTransport()
    instance = client(transport)
    request = asyncio.create_task(instance.embed(BlockingSequence()))
    deadline = time.monotonic() + 1.0
    while not started.is_set() and time.monotonic() < deadline:
        await asyncio.sleep(0.005)
    assert started.is_set()
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request

    closing = asyncio.create_task(instance.close())
    await asyncio.sleep(0.02)
    assert not closing.done()
    release.set()
    await closing
    assert not transport.calls
    assert transport.closed == 1
    thread_deadline = time.monotonic() + 1.0
    while (
        any(thread.name.startswith("openai-validation") for thread in threading.enumerate())
        and time.monotonic() < thread_deadline
    ):
        await asyncio.sleep(0.005)
    assert not any(thread.name.startswith("openai-validation") for thread in threading.enumerate())


@pytest.mark.asyncio
async def test_unexpected_response_access_failure_is_redacted_sync_and_async() -> None:
    class ExplodingResponse:
        def model_dump_json(self) -> str:
            raise RuntimeError(SECRET)

    async_instance = client(FakeTransport(ExplodingResponse()))
    with pytest.raises(OpenAIEmbeddingError) as async_caught:
        await async_instance.embed(("first", "second"))
    assert async_caught.value.code == "embedding_response_invalid"
    assert SECRET not in "".join(traceback.format_exception(async_caught.value))
    await async_instance.close()

    class SyncTransport(FakeSyncTransport):
        def create_embeddings(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            return ExplodingResponse()

    sync_instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=SyncTransport())
    with pytest.raises(OpenAIEmbeddingError) as sync_caught:
        sync_instance.embed(("first", "second"))
    assert sync_caught.value.code == "embedding_response_invalid"
    assert SECRET not in "".join(traceback.format_exception(sync_caught.value))
    sync_instance.close()


def test_synchronous_client_threads_overlap_and_enforce_bound() -> None:
    transport = FakeSyncTransport(delay=0.05)
    instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport)

    def call() -> EmbeddingBatchResult | OpenAIEmbeddingError:
        try:
            return instance.embed(("first", "second"))
        except OpenAIEmbeddingError as error:
            return error

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: call(), range(4)))

    assert sum(isinstance(item, EmbeddingBatchResult) for item in results) == 2
    assert (
        sum(
            isinstance(item, OpenAIEmbeddingError) and item.code == "embedding_overloaded"
            for item in results
        )
        == 2
    )
    assert transport.peak_active == 2
    with instance:
        assert (
            instance.probe(("first", "second"), backend_revision="backend-2026-09").dimensions == 3
        )
    assert transport.closed == 1
    with pytest.raises(OpenAIEmbeddingError) as caught:
        instance.embed(("first", "second"))
    assert caught.value.code == "embedding_client_closed"


def test_synchronous_overload_precedes_rejected_input_scanning() -> None:
    transport = FakeSyncTransport(delay=0.1)
    instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport)
    with ThreadPoolExecutor(max_workers=2) as pool:
        active = tuple(pool.submit(instance.embed, ("first", "second")) for _ in range(2))
        deadline = time.monotonic() + 1.0
        while transport.active != 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert transport.active == 2
        with pytest.raises(OpenAIEmbeddingError) as caught:
            instance.embed(object())  # type: ignore[arg-type]
        assert caught.value.code == "embedding_overloaded"
        assert all(call.result(timeout=1.0).dimensions == 3 for call in active)
    instance.close()


def test_synchronous_client_uses_shared_redacted_failure_validation() -> None:
    transport = FakeSyncTransport(failure=RuntimeError(SECRET))
    instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        instance.embed(("first", "second"))
    assert caught.value.code == "embedding_request_failed"
    assert SECRET not in str(caught.value)
    assert len(transport.calls) == 1


def test_sync_close_waits_until_response_validation_finishes() -> None:
    parse_started = threading.Event()
    release_parse = threading.Event()
    payload = response()

    class BlockingResponse:
        object = payload["object"]
        model = payload["model"]
        data = payload["data"]

        def model_dump_json(self) -> str:
            parse_started.set()
            assert release_parse.wait(timeout=2.0)
            return json.dumps(payload)

    class Transport(FakeSyncTransport):
        def create_embeddings(self, **kwargs: Any) -> object:
            self.calls.append(kwargs)
            return BlockingResponse()

    transport = Transport()
    instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport)
    with ThreadPoolExecutor(max_workers=2) as pool:
        request = pool.submit(instance.embed, ("first", "second"))
        assert parse_started.wait(timeout=1.0)
        closing = pool.submit(instance.close)
        time.sleep(0.02)
        assert not closing.done()
        release_parse.set()
        assert request.result(timeout=1.0).dimensions == 3
        closing.result(timeout=1.0)
    assert transport.closed == 1


def test_sync_close_redacts_failure_and_retries_cleanup() -> None:
    class FlakyCloseTransport(FakeSyncTransport):
        def __init__(self) -> None:
            super().__init__()
            self.close_attempts = 0

        def close(self) -> None:
            self.close_attempts += 1
            if self.close_attempts == 1:
                raise RuntimeError(SECRET)
            self.closed += 1

    transport = FlakyCloseTransport()
    instance = OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        instance.close()
    assert caught.value.code == "embedding_close_failed"
    assert caught.value.__cause__ is None
    assert SECRET not in "".join(traceback.format_exception(caught.value))

    instance.close()
    assert transport.close_attempts == 2
    assert transport.closed == 1


@pytest.mark.parametrize("credential", [None, "", 123, "bad\ncredential"])
def test_sync_credential_callback_fails_closed(credential: object) -> None:
    with pytest.raises(ValueError, match="invalid credential"):
        embedding_module._validated_credential(credential)


def test_official_transports_pass_the_configured_retries_to_the_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R3 Batch 6 (decision 315): ``transport_retries`` is the SDK ``max_retries`` of both
    # transports; every attempt keeps the same timeout, redirect and proxy settings.
    instances: list[Any] = []

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            instances.append(self)

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    monkeypatch.setattr(openai, "AsyncOpenAI", FakeClient)
    monkeypatch.setattr(openai, "DefaultHttpxClient", lambda **kwargs: SimpleNamespace())
    monkeypatch.setattr(openai, "DefaultAsyncHttpxClient", lambda **kwargs: SimpleNamespace())
    embedding_module._OfficialEmbeddingTransport(config(transport_retries=2), lambda: SECRET)
    embedding_module._OfficialAsyncEmbeddingTransport(config(transport_retries=3), lambda: SECRET)

    assert [item.arguments["max_retries"] for item in instances] == [2, 3]
    assert {item.arguments["timeout"] for item in instances} == {0.5}


def test_official_synchronous_transport_disables_redirects_and_extensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    instances: list[Any] = []

    class Embeddings:
        def __init__(self, owner: Any) -> None:
            self.owner = owner

        def create(self, **kwargs: Any) -> object:
            assert self.owner.arguments["api_key"] == SECRET
            calls.append(kwargs)
            return response()

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            self.arguments = kwargs
            self.embeddings = Embeddings(self)
            self.closed = False
            instances.append(self)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        openai,
        "DefaultHttpxClient",
        lambda **kwargs: SimpleNamespace(arguments=kwargs),
    )
    transport = embedding_module._OfficialEmbeddingTransport(config(), lambda: SECRET)
    transport.create_embeddings(
        input_texts=("first", "second"),
        model="reviewed-embedding-model",
        dimensions=3,
        encoding_format="float",
        timeout_seconds=0.5,
    )
    transport.close()

    assert instances[0].arguments["max_retries"] == 0
    assert instances[0].arguments["http_client"].arguments == {
        "follow_redirects": False,
        "trust_env": False,
        # Default trust store; a configured CA bundle passes a verifying context.
        "verify": True,
    }
    assert "extra_body" not in calls[0]
    assert instances[0].closed


@pytest.mark.parametrize("variable", FORBIDDEN_AMBIENT_OPENAI_VARIABLES)
def test_official_embedding_transports_reject_ambient_sdk_configuration(
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(variable, SECRET)

    for transport in (
        embedding_module._OfficialEmbeddingTransport,
        embedding_module._OfficialAsyncEmbeddingTransport,
    ):
        with pytest.raises(RuntimeError, match="Ambient OpenAI SDK configuration"):
            transport(config(), lambda: SECRET)


@pytest.mark.parametrize(
    "code",
    [
        "embedding_timeout",
        "embedding_http_refused",
        "embedding_response_invalid",
        "embedding_request_failed",
    ],
)
async def test_async_transport_preserves_typed_embedding_failure(code: str) -> None:
    failure = OpenAIEmbeddingError(code, "labelled fixed transport failure")
    transport = FakeTransport(failure=failure)
    async with client(transport) as instance:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await instance.embed(("text",))
        assert caught.value is failure and caught.value.code == code
    assert transport.closed == 1 and transport.active == 0


@pytest.mark.parametrize(
    "code",
    [
        "embedding_timeout",
        "embedding_http_refused",
        "embedding_response_invalid",
        "embedding_request_failed",
    ],
)
def test_sync_transport_preserves_typed_embedding_failure(code: str) -> None:
    failure = OpenAIEmbeddingError(code, "labelled fixed transport failure")
    transport = FakeSyncTransport(failure=failure)
    with OpenAIEmbeddingClient(config(), lambda: SECRET, transport=transport) as instance:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            instance.embed(("text",))
        assert caught.value is failure and caught.value.code == code
    assert transport.closed == 1 and transport.active == 0
