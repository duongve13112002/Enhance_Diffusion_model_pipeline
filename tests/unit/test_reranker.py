"""Reranker profile and the ``rerank-v1`` client contract (R3-CONCEPT-RETRIEVAL; R-258).

Labelled doubles only: ``httpx.MockTransport`` and a loopback ``http.server`` stand in for the
reranker service (its process and model backend are a later batch). No model is loaded and no
real credential is read; the service key is a generated dummy.
"""

from __future__ import annotations

import asyncio
import copy
import json
import secrets
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.qwen_reranker_artifacts import QWEN3_RERANKER_MANIFEST_SHA256
from image_correction.reranker import (
    RERANK_IDENTITY_HEADER,
    RERANK_PROTOCOL_HEADER,
    RERANK_PROTOCOL_VERSION,
    RERANK_ROUTE,
    RerankerClient,
    RerankerClientSettings,
    RerankerError,
    RerankerProfile,
    load_reranker_profile,
    parse_rerank_response,
    rerank_bearer_authorization,
    reranker_client_from_profile,
)
from image_correction.secrets import SecretLoadError

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path("configs/services/reranker.example.yaml")
MODEL = "Qwen/Qwen3-Reranker-0.6B"


def raw_profile() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))["reranker"]
    return copy.deepcopy(data)


def profile_with(block: str, **changes: Any) -> RerankerProfile:
    raw = raw_profile()
    raw[block].update(changes)
    return RerankerProfile.model_validate(raw)


def test_committed_example_loads_with_its_stated_values() -> None:
    profile = load_reranker_profile(ROOT, EXAMPLE)
    service = profile.service
    assert service.identity.model == MODEL
    assert (service.identity.dtype, service.identity.allow_tf32) == ("float16", False)
    assert service.device_ids == ("cuda:0",) and service.attention_implementation == "sdpa"
    assert service.gpu_sharing is not None and service.max_vram_bytes_per_worker > 0
    assert service.allow_download is False
    assert service.manifest_sha256 == QWEN3_RERANKER_MANIFEST_SHA256
    assert service.resource_probe_timeout_seconds == 10.0
    assert profile.client.provider == "managed_local"
    assert profile.client.identity == profile.service.identity
    assert profile.client.max_attempts == 2


@pytest.mark.parametrize("block", ["service", "client"])
def test_every_missing_reranker_key_is_refused(block: str) -> None:
    for key in raw_profile()[block]:
        raw = raw_profile()
        del raw[block][key]
        with pytest.raises(ValidationError):
            RerankerProfile.model_validate(raw)
    for key in raw_profile()[block]["identity"]:
        raw = raw_profile()
        del raw[block]["identity"][key]
        with pytest.raises(ValidationError):
            RerankerProfile.model_validate(raw)


def test_identity_digest_binds_every_score_relevant_field() -> None:
    identity = load_reranker_profile(ROOT, EXAMPLE).service.identity
    changed = {
        "instruction": "Judge relevance.",
        "dtype": "bfloat16",
        "allow_tf32": True,
        "max_length_tokens": 512,
        "revision": "0" * 40,
    }
    digests = {identity.model_copy(update={k: v}).digest() for k, v in changed.items()}
    assert identity.digest() not in digests and len(digests) == len(changed)


@pytest.mark.parametrize(
    "changes",
    [{"allow_tf32": "false"}, {"allow_tf32": 0}, {"dtype": "int8"}, {"max_length_tokens": 0}],
)
def test_invalid_identity_values_are_refused(changes: dict[str, Any]) -> None:
    raw = raw_profile()
    for block in ("service", "client"):
        raw[block]["identity"].update(changes)
    with pytest.raises(ValidationError):
        RerankerProfile.model_validate(raw)


def gpu_service(**changes: Any) -> dict[str, Any]:
    lease = {
        "mode": "host_lease",
        "lease_directory": ".tmp/gpu-lease",
        "lease_timeout_seconds": 30.0,
    }
    values: dict[str, Any] = {
        "device_ids": ["cuda:0", "cuda:1"],
        "gpu_sharing": lease,
        "max_vram_bytes_per_worker": 2_000_000_000,
    }
    values.update(changes)
    return values


def test_a_cpu_downloading_profile_is_accepted() -> None:
    raw = raw_profile()
    raw["service"].update(
        {
            "device_ids": ["cpu"],
            "gpu_sharing": None,
            "max_vram_bytes_per_worker": 0,
            "allow_download": True,
            "manifest_sha256": None,
            "attention_implementation": "eager",
            "resource_probe_timeout_seconds": 3.5,
        }
    )
    for block in ("service", "client"):
        raw[block]["identity"].update({"dtype": "float32", "allow_tf32": True})
    service = RerankerProfile.model_validate(raw).service
    assert service.device_ids == ("cpu",) and service.attention_implementation == "eager"
    assert service.resource_probe_timeout_seconds == 3.5 and service.identity.allow_tf32


def test_non_default_service_and_client_values_are_accepted() -> None:
    raw = raw_profile()
    raw["service"].update(gpu_service())
    raw["service"].update(
        {
            "manifest_sha256": "a" * 64,
            "unload_when_idle": False,
            "idle_timeout_seconds": 120.0,
        }
    )
    raw["service"]["api"].update(
        {
            "bind_host": "0.0.0.0",
            "allow_remote_bind": True,
            "tls": {
                "mode": "https",
                "certificate_file": ".secrets/reranker.crt",
                "private_key_file": ".secrets/reranker.key",
            },
        }
    )
    raw["client"].update(
        {
            "provider": "external",
            "base_url": "https://rerank.example.org:8443",
            "allow_remote_endpoint": True,
            "max_documents_per_request": 8,
            "max_attempts": 4,
        }
    )
    for block in ("service", "client"):
        raw[block]["identity"]["dtype"] = "bfloat16"
    profile = RerankerProfile.model_validate(raw)
    assert profile.service.device_ids == ("cuda:0", "cuda:1")
    assert profile.client.provider == "external"
    assert profile.client.identity.dtype == "bfloat16"


@pytest.mark.parametrize(
    "changes",
    [
        {"device_ids": []},
        {"device_ids": ["gpu"]},
        {"device_ids": ["cpu", "cuda:0"]},
        {"device_ids": ["cuda:0", "cuda:0"]},
        # Beyond the lease's index range, so it could load outside the lease.
        {"device_ids": ["cuda:100"]},
        {"device_ids": ["cuda:01"]},
        {"device_ids": ["cpu"]},
        gpu_service(gpu_sharing=None),
        gpu_service(max_vram_bytes_per_worker=0),
        {"max_vram_bytes_per_worker": -1},
        {"manifest_sha256": None},
        {"allow_download": True},
        {"manifest_sha256": "A" * 64},
        {"attention_implementation": "flash_attention_2"},
        {"attention_implementation": None},
        {"resource_probe_timeout_seconds": 0.0},
        {"resource_probe_timeout_seconds": float("nan")},
        {"resource_probe_timeout_seconds": "10"},
        {"snapshot_path": "./models"},
        {"snapshot_path": "../models/x"},
        {"snapshot_path": "/models/x"},
        {"snapshot_path": "C:/models/x"},
        {"snapshot_path": "models/../data"},
        {"cache_path": ".tmp/reranker"},
        {"temp_path": ".cache/reranker"},
        {"unload_when_idle": False},
        {"request_timeout_seconds": float("inf")},
        {"request_timeout_seconds": 0.0},
        {"max_batch_pairs": 0},
        {"max_queue_requests": -1},
        {"max_ram_bytes": True},
        {"extra": 1},
    ],
)
def test_invalid_service_values_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        profile_with("service", **changes)


@pytest.mark.parametrize(
    "api",
    [
        {"bind_host": "0.0.0.0"},
        {"bind_host": "0.0.0.0", "allow_remote_bind": True},
        {"inbound_api_key_file": "reranker.key"},
        {"inbound_api_key_file": ".secrets/a/b"},
        {"port": 0},
        {"tls": {"mode": "none", "certificate_file": ".secrets/c", "private_key_file": None}},
        {"tls": {"mode": "https", "certificate_file": None, "private_key_file": None}},
        {
            "tls": {
                "mode": "https",
                "certificate_file": "certs/c.pem",
                "private_key_file": ".secrets/k",
            }
        },
    ],
)
def test_invalid_service_api_values_are_refused(api: dict[str, Any]) -> None:
    raw = raw_profile()
    raw["service"]["api"].update(api)
    with pytest.raises(ValidationError):
        RerankerProfile.model_validate(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"provider": "remote"},
        {"base_url": "http://127.0.0.1:8095/"},
        {"base_url": "http://127.0.0.1:8095/v1"},
        {"base_url": "http://localhost:8095"},
        {"base_url": "http://127.0.0.1:8096"},
        {"base_url": "https://rerank.example.org:8443", "allow_remote_endpoint": True},
        {"allow_remote_endpoint": True},
        {"provider": "external"},
        {"provider": "external", "base_url": "http://rerank.example.org:8095"},
        {"api_key_file": ".secrets/../key"},
        {"tls_ca_bundle_file": ".secrets/ca.pem"},
        {"max_documents_per_request": 81},
        {"max_query_characters": 2001},
        {"max_document_characters": 8193},
        {"identity": {**raw_profile()["client"]["identity"], "instruction": "Other."}},
        {"total_deadline_seconds": 0.5},
        {"retry_backoff_seconds": float("nan")},
        {"max_attempts": 0},
        {"max_response_bytes": 0},
    ],
)
def test_invalid_client_values_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        profile_with("client", **changes)


def write_profile(root: Path, text: str) -> Path:
    (root / "configs").mkdir()
    (root / "configs" / "r.yaml").write_text(text, encoding="utf-8")
    return Path("configs/r.yaml")


@pytest.mark.parametrize(
    "text",
    ["", "reranker: {}\nother: 1\n", "reranker: 1\nreranker: 2\n", "reranker: [\n", "- a\n"],
)
def test_bad_profile_files_are_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValueError):
        load_reranker_profile(tmp_path, write_profile(tmp_path, text))


def test_a_profile_outside_configs_is_refused(tmp_path: Path) -> None:
    (tmp_path / "r.yaml").write_text((ROOT / EXAMPLE).read_text(encoding="utf-8"), "utf-8")
    with pytest.raises(ValueError, match="under configs"):
        load_reranker_profile(tmp_path, Path("r.yaml"))


def client_settings(**changes: Any) -> RerankerClientSettings:
    settings = load_reranker_profile(ROOT, EXAMPLE).client
    return settings.model_copy(update=changes)


DUMMY_KEY = "dummy-" + secrets.token_hex(8)


class Chunks(httpx.AsyncByteStream):
    """A body that streams like a socket (httpx pre-reads in-memory ``content``)."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> Any:
        for chunk in self._chunks:
            yield chunk


def streamed(
    status: int, body: bytes, headers: dict[str, str] | None = None, *, length: bool = True
) -> httpx.Response:
    headers = dict(headers or {})
    if length:
        headers["content-length"] = str(len(body))
    return httpx.Response(status, headers=headers, stream=Chunks([body[:10], body[10:]]))


def answer(
    settings: RerankerClientSettings,
    results: list[tuple[int, float]],
    *,
    status: int = 200,
    identity: str | None = None,
    protocol: str | None = RERANK_PROTOCOL_VERSION,
) -> httpx.Response:
    headers = {RERANK_IDENTITY_HEADER: identity or settings.identity.digest()}
    if protocol is not None:
        headers[RERANK_PROTOCOL_HEADER] = protocol
    body = {
        "id": "r1",
        "model": settings.identity.model,
        "usage": {"prompt_tokens": 10, "total_tokens": 10},
        "results": [{"index": i, "relevance_score": s} for i, s in results],
    }
    return streamed(status, json.dumps(body).encode(), headers)


def error(status: int, code: str) -> httpx.Response:
    return streamed(status, json.dumps({"error": {"code": code}}).encode())


class Clock:
    """Labelled fake monotonic clock; ``sleep`` advances it instead of waiting."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    settings: RerankerClientSettings,
    handler: Callable[[httpx.Request], httpx.Response],
    clock: Clock | None = None,
) -> tuple[RerankerClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    clock = clock or Clock()
    client = RerankerClient(
        settings,
        authorization=rerank_bearer_authorization(DUMMY_KEY),
        ca_bundle=None,
        transport=httpx.MockTransport(record),
        monotonic=clock,
        sleep=clock.sleep,
    )
    return client, seen


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def test_rerank_sends_the_versioned_request_and_returns_sorted_scores() -> None:
    settings = client_settings()
    client, seen = make_client(settings, lambda request: answer(settings, [(1, 0.9), (0, 0.2)]))
    result = run(client.rerank("phở bò", ["doc a", "doc b", "doc c"], top_n=2))
    assert [(s.index, s.relevance_score) for s in result.scores] == [(1, 0.9), (0, 0.2)]
    assert result.identity_sha256 == settings.identity.digest() == client.identity_sha256
    (request,) = seen
    assert request.method == "POST" and request.url.path == RERANK_ROUTE
    assert str(request.url).startswith(settings.base_url)
    assert request.headers["authorization"] == f"Bearer {DUMMY_KEY}"
    assert request.headers[RERANK_PROTOCOL_HEADER] == RERANK_PROTOCOL_VERSION
    assert request.headers["accept-encoding"] == "identity"
    assert json.loads(request.content) == {
        "model": MODEL,
        "query": "phở bò",
        "documents": ["doc a", "doc b", "doc c"],
        "top_n": 2,
        "instruction": settings.identity.instruction,
    }
    assert DUMMY_KEY not in repr(client)


@pytest.mark.parametrize(
    ("response_kwargs", "code"),
    [
        ({"identity": "0" * 64}, "identity_mismatch"),
        ({"protocol": None}, "protocol_mismatch"),
        ({"protocol": "rerank-v2"}, "protocol_mismatch"),
    ],
)
def test_a_foreign_identity_or_protocol_is_refused(
    response_kwargs: dict[str, Any], code: str
) -> None:
    settings = client_settings()
    client, seen = make_client(
        settings, lambda request: answer(settings, [(0, 0.5)], **response_kwargs)
    )
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1))
    assert caught.value.code == code and len(seen) == 1


def test_a_retryable_status_is_retried_after_the_backoff() -> None:
    settings = client_settings()
    replies = iter([error(503, "overloaded"), answer(settings, [(0, 0.5)])])
    clock = Clock()
    client, seen = make_client(settings, lambda request: next(replies), clock)
    result = run(client.rerank("q", ["d"], top_n=1))
    assert len(seen) == 2 and clock.sleeps == [settings.retry_backoff_seconds]
    assert result.scores[0].relevance_score == 0.5


def test_retries_stop_at_max_attempts_with_the_last_error_code() -> None:
    settings = client_settings(max_attempts=3)
    client, seen = make_client(settings, lambda request: error(429, "rate_limited"))
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1))
    assert caught.value.code == "rate_limited" and len(seen) == 3


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (error(400, "documents_too_long"), "documents_too_long"),
        (error(401, "unauthorized"), "unauthorized"),
        (error(500, "Bad Code!"), "rerank_error"),
        (streamed(500, b"<html>"), "rerank_error"),
        (streamed(500, b"x" * 20_000, length=False), "rerank_error"),
        (streamed(302, b"", {"location": "https://elsewhere.example"}), "rerank_error"),
    ],
)
def test_a_non_retryable_status_ends_the_call_with_its_code(
    response: httpx.Response, code: str
) -> None:
    settings = client_settings()
    client, seen = make_client(settings, lambda request: response)
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1))
    assert caught.value.code == code and len(seen) == 1


def test_transport_errors_are_retried_then_reported_unavailable() -> None:
    settings = client_settings()

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client, seen = make_client(settings, refuse)
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1))
    assert caught.value.code == "rerank_unavailable" and len(seen) == 2


def test_the_deadline_bounds_the_retries() -> None:
    settings = client_settings(
        max_attempts=5, total_deadline_seconds=1.0, retry_backoff_seconds=0.1
    )
    clock = Clock()

    def slow_failure(request: httpx.Request) -> httpx.Response:
        clock.now += 0.4
        return error(503, "overloaded")

    client, seen = make_client(settings, slow_failure, clock)
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1))
    assert caught.value.code == "deadline_exceeded" and len(seen) == 2


def test_a_caller_deadline_already_past_sends_nothing() -> None:
    settings = client_settings()
    clock = Clock()
    client, seen = make_client(settings, lambda request: answer(settings, [(0, 0.5)]), clock)
    with pytest.raises(RerankerError) as caught:
        run(client.rerank("q", ["d"], top_n=1, deadline_monotonic=clock.now - 1))
    assert caught.value.code == "deadline_exceeded" and seen == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": "", "documents": ["d"], "top_n": 1},
        {"query": "   ", "documents": ["d"], "top_n": 1},
        {"query": "q" * 2001, "documents": ["d"], "top_n": 1},
        {"query": "q", "documents": [], "top_n": 1},
        {"query": "q", "documents": "d", "top_n": 1},
        {"query": "q", "documents": ["d"] * 81, "top_n": 1},
        {"query": "q", "documents": ["d", ""], "top_n": 1},
        {"query": "q", "documents": ["x" * 8193], "top_n": 1},
        {"query": "q", "documents": ["d", 3], "top_n": 1},
        {"query": "q", "documents": ["d"], "top_n": 0},
        {"query": "q", "documents": ["d"], "top_n": 2},
        {"query": "q", "documents": ["d"], "top_n": True},
        {"query": "q", "documents": ["d"], "top_n": 1, "deadline_monotonic": float("nan")},
        {"query": "q", "documents": ["d"], "top_n": 1, "deadline_monotonic": True},
    ],
)
def test_invalid_requests_are_refused_before_sending(kwargs: dict[str, Any]) -> None:
    settings = client_settings()
    client, seen = make_client(settings, lambda request: answer(settings, [(0, 0.5)]))
    query, documents, top_n = kwargs.pop("query"), kwargs.pop("documents"), kwargs.pop("top_n")
    with pytest.raises(RerankerError) as caught:
        run(client.rerank(query, documents, top_n=top_n, **kwargs))
    assert caught.value.code == "request_invalid" and seen == []


def test_an_oversized_answer_is_refused_by_header_and_by_stream() -> None:
    settings = client_settings(max_response_bytes=64)
    client, _ = make_client(settings, lambda request: answer(settings, [(0, 0.5)]))
    with pytest.raises(RerankerError, match="response_too_large"):
        run(client.rerank("q", ["d"], top_n=1))

    def unannounced(request: httpx.Request) -> httpx.Response:
        headers = {
            RERANK_PROTOCOL_HEADER: RERANK_PROTOCOL_VERSION,
            RERANK_IDENTITY_HEADER: settings.identity.digest(),
        }
        return streamed(200, b"x" * 80, headers, length=False)

    client, _ = make_client(settings, unannounced)
    with pytest.raises(RerankerError, match="response_too_large"):
        run(client.rerank("q", ["d"], top_n=1))


def test_bearer_values_and_keys_are_checked() -> None:
    with pytest.raises(RerankerError, match="service_key_invalid"):
        rerank_bearer_authorization("two words")
    with pytest.raises(ValueError):
        RerankerClient(client_settings(), authorization=b"Basic x", ca_bundle=None)
    settings = client_settings()

    def unavailable(path: str) -> str:
        raise SecretLoadError()

    with pytest.raises(RerankerError, match="service_key_unavailable"):
        reranker_client_from_profile(ROOT, settings, read_service_key=unavailable)
    client = reranker_client_from_profile(ROOT, settings, read_service_key=lambda path: DUMMY_KEY)
    assert isinstance(client, RerankerClient) and DUMMY_KEY not in repr(client)


@pytest.fixture
def loopback_server() -> Iterator[tuple[int, list[dict[str, Any]]]]:
    """Labelled double: a real loopback HTTP server speaking rerank-v1 with fixed scores."""

    settings = client_settings()
    received: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["content-length"])
            received.append(
                {
                    "path": self.path,
                    "authorization": self.headers["authorization"],
                    "body": json.loads(self.rfile.read(length)),
                }
            )
            documents = received[-1]["body"]["documents"]
            ranked = sorted(range(len(documents)), key=lambda i: -len(documents[i]))
            body = json.dumps(
                {
                    "id": "loopback",
                    "model": MODEL,
                    "usage": {"prompt_tokens": 7, "total_tokens": 7},
                    "results": [
                        {"index": i, "relevance_score": 1.0 / (rank + 1)}
                        for rank, i in enumerate(ranked[: received[-1]["body"]["top_n"]])
                    ],
                }
            ).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.send_header(RERANK_PROTOCOL_HEADER, RERANK_PROTOCOL_VERSION)
            self.send_header(RERANK_IDENTITY_HEADER, settings.identity.digest())
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_client_talks_to_a_real_loopback_server(
    loopback_server: tuple[int, list[dict[str, Any]]],
) -> None:
    port, received = loopback_server
    settings = client_settings(base_url=f"http://127.0.0.1:{port}")
    client = reranker_client_from_profile(ROOT, settings, read_service_key=lambda path: DUMMY_KEY)

    async def both() -> list[Any]:
        return list(
            await asyncio.gather(
                client.rerank("q", ["aa", "a", "aaa"], top_n=2),
                client.rerank("q", ["b", "bbbb"], top_n=1),
            )
        )

    first, second = run(both())
    assert [s.index for s in first.scores] == [2, 0] and second.scores[0].index == 1
    assert {item["path"] for item in received} == {RERANK_ROUTE}
    assert {item["authorization"] for item in received} == {f"Bearer {DUMMY_KEY}"}


def payload(results: list[dict[str, Any]], **changes: Any) -> bytes:
    body = {
        "id": "x",
        "model": MODEL,
        "usage": {"prompt_tokens": 1, "total_tokens": 2},
        "results": results,
    }
    body.update(changes)
    return json.dumps(body).encode()


def parse(raw: bytes, documents: int = 3, top_n: int = 2) -> Any:
    return parse_rerank_response(
        raw, model=MODEL, documents=documents, top_n=top_n, identity_sha256="a" * 64
    )


GOOD = [{"index": 2, "relevance_score": 0.7}, {"index": 0, "relevance_score": 0.7}]


def test_a_well_formed_answer_with_tied_scores_is_accepted() -> None:
    parsed = parse(payload(GOOD))
    assert [s.index for s in parsed.scores] == [2, 0]
    assert (parsed.prompt_tokens, parsed.total_tokens) == (1, 2)


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"\xff",
        payload([{"index": 0, "relevance_score": 0.5}]),
        payload([{"index": 0, "relevance_score": 0.5}, {"index": 0, "relevance_score": 0.4}]),
        payload([{"index": 0, "relevance_score": 0.4}, {"index": 1, "relevance_score": 0.5}]),
        payload([{"index": 0, "relevance_score": 1.5}, {"index": 1, "relevance_score": 0.5}]),
        payload([{"index": 3, "relevance_score": 0.5}, {"index": 1, "relevance_score": 0.4}]),
        payload([{"index": True, "relevance_score": 0.5}, {"index": 2, "relevance_score": 0.4}]),
        payload([{"index": 0, "relevance_score": True}, {"index": 2, "relevance_score": 0.4}]),
        payload([{"index": 0, "relevance_score": "0.5"}, {"index": 2, "relevance_score": 0.4}]),
        payload(
            [{"index": 0, "relevance_score": 0.5, "x": 1}, {"index": 2, "relevance_score": 0.4}]
        ),
        payload(GOOD, model="other/model"),
        payload(GOOD, id=""),
        payload(GOOD, usage={"prompt_tokens": 3, "total_tokens": 2}),
        payload(GOOD, usage={"prompt_tokens": -1, "total_tokens": 2}),
        payload(GOOD, usage={"prompt_tokens": 1}),
        payload(GOOD, extra=1),
        b'{"id": "x", "id": "y"}',
        b"[" * 200 + b"]" * 200,
    ],
)
def test_malformed_answers_are_refused(raw: bytes) -> None:
    with pytest.raises(RerankerError, match="response_invalid"):
        parse(raw)


ENTRY = st.fixed_dictionaries(
    {
        "index": st.one_of(st.integers(-2, 6), st.booleans()),
        "relevance_score": st.one_of(
            st.floats(-0.5, 1.5),
            st.sampled_from([float("nan"), float("inf"), float("-inf")]),
            st.integers(-1, 2),
        ),
    }
)


@given(st.lists(ENTRY, max_size=6), st.integers(1, 5), st.integers(1, 5))
def test_any_accepted_answer_satisfies_the_rerank_invariant(
    results: list[dict[str, Any]], documents: int, top_n: int
) -> None:
    try:
        parsed = parse(payload(results), documents=documents, top_n=top_n)
    except RerankerError as caught:
        assert caught.code == "response_invalid"
        return
    indices = [score.index for score in parsed.scores]
    values = [score.relevance_score for score in parsed.scores]
    assert len(indices) == top_n == len(set(indices))
    assert all(0 <= index < documents for index in indices)
    assert all(0.0 <= value <= 1.0 for value in values)
    assert values == sorted(values, reverse=True)


@given(
    st.integers(1, 6).flatmap(
        lambda n: st.tuples(
            st.just(n),
            st.permutations(range(n)),
            st.lists(st.floats(0.0, 1.0), min_size=n, max_size=n),
        )
    ),
    st.data(),
)
def test_every_well_formed_answer_is_accepted(sample: Any, data: Any) -> None:
    documents, order, scores = sample
    top_n = data.draw(st.integers(1, documents))
    ranked = sorted(scores, reverse=True)[:top_n]
    results = [{"index": i, "relevance_score": s} for i, s in zip(order, ranked, strict=False)]
    parsed = parse(payload(results), documents=documents, top_n=top_n)
    assert [(s.index, s.relevance_score) for s in parsed.scores] == [
        (r["index"], r["relevance_score"]) for r in results
    ]
