"""R3-CONCEPT-WIRING C2: the thin client of the concept-retrieval route (labelled HTTP double)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

from image_correction.concept_retrieval_client import (
    IDENTITY_UNBOUND,
    ConceptRetrievalClientError,
    KnowledgeConceptClient,
)
from image_correction.concept_retrieval_contracts import (
    CONCEPT_RETRIEVAL_CONTRACT_VERSION,
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    canonical_response_bytes,
)
from image_correction.config import MergedConceptClientSettings
from image_correction.knowledge_service_identity import CONCEPT_RETRIEVAL_ROUTE

SHA = "b" * 64
KEY = b"Bearer concept-test-key-0123456789"
Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def settings(**changes: Any) -> MergedConceptClientSettings:
    values: dict[str, Any] = {
        "base_url": "http://127.0.0.1:8090",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/knowledge-concepts.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 1.0,
        "retrieval_seconds": 2.0,
        "max_response_bytes": 65_536,
    }
    return MergedConceptClientSettings.model_validate({**values, **changes})


def request(job: str = "job-1", text: str = "no onion please") -> ConceptRetrievalRequest:
    return ConceptRetrievalRequest(contract_version="concept-retrieval-v1", job_id=job, text=text)


def answer_for(item: ConceptRetrievalRequest, **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
        "job_id": item.job_id,
        "request_sha256": item.sha256(),
        "status": "failed",
        "failure": "no_mentions",
        "identity": None,
        "concepts": [],
        "withheld": [],
        "seconds": 0.1,
    }
    return {**base, **changes}


def ok_response(item: ConceptRetrievalRequest) -> httpx.Response:
    parsed = ConceptRetrievalResponse.model_validate(answer_for(item))
    return httpx.Response(
        200, content=canonical_response_bytes(parsed), headers={"content-type": "application/json"}
    )


def client_for(
    handler: Handler, configured: MergedConceptClientSettings | None = None
) -> KnowledgeConceptClient:
    return KnowledgeConceptClient(
        configured or settings(),
        authorization=KEY,
        ca_bundle=None,
        transport=httpx.MockTransport(handler),
    )


def run(client: KnowledgeConceptClient, item: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
    return asyncio.run(client.retrieve(item))


def code_of(client: KnowledgeConceptClient, item: ConceptRetrievalRequest) -> str:
    with pytest.raises(ConceptRetrievalClientError) as caught:
        run(client, item)
    return caught.value.code


def test_one_post_with_the_scoped_key_returns_the_verified_response() -> None:
    seen: list[httpx.Request] = []
    item = request()

    def handler(received: httpx.Request) -> httpx.Response:
        seen.append(received)
        return ok_response(item)

    parsed = run(client_for(handler), item)
    assert parsed.failure == "no_mentions"
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert seen[0].url.path == CONCEPT_RETRIEVAL_ROUTE
    assert seen[0].headers["authorization"] == KEY.decode()
    assert json.loads(seen[0].content) == item.model_dump(mode="json")


def test_the_key_is_not_in_the_repr_or_in_an_error() -> None:
    client = client_for(lambda received: httpx.Response(500, content=b"boom"))
    assert "concept-test-key" not in repr(client)
    with pytest.raises(ConceptRetrievalClientError) as caught:
        run(client, request())
    assert "concept-test-key" not in str(caught.value)


@pytest.mark.parametrize("authorization", [b"", b"Basic abc", "Bearer text", None])
def test_the_authorization_must_be_a_bearer_bytes_value(authorization: Any) -> None:
    with pytest.raises(ValueError, match="Bearer"):
        KnowledgeConceptClient(
            settings(), authorization=authorization, ca_bundle=None, transport=None
        )


def test_a_service_error_code_is_kept_when_it_is_well_formed() -> None:
    body = json.dumps({"error": {"code": "service_identity_required", "message": "no"}})
    client = client_for(lambda received: httpx.Response(403, content=body.encode()))
    assert code_of(client, request()) == "service_identity_required"


@pytest.mark.parametrize(
    ("status", "content", "expected"),
    [
        (503, b"not json", "knowledge_http_503"),
        (500, b"", "knowledge_http_500"),
        (422, json.dumps({"error": {"code": "Bad Code!"}}).encode(), "knowledge_http_422"),
        (404, json.dumps({"error": "x"}).encode(), "knowledge_http_404"),
        (204, b"", "knowledge_error"),
    ],
)
def test_a_malformed_or_missing_error_body_maps_to_a_status_code(
    status: int, content: bytes, expected: str
) -> None:
    client = client_for(lambda received: httpx.Response(status, content=content))
    assert code_of(client, request()) == expected


def test_a_redirect_is_refused_not_followed() -> None:
    calls: list[str] = []

    def handler(received: httpx.Request) -> httpx.Response:
        calls.append(str(received.url))
        return httpx.Response(307, headers={"location": "http://127.0.0.1:9/elsewhere"})

    assert code_of(client_for(handler), request()) == "redirect_refused"
    assert len(calls) == 1


def test_a_transport_failure_and_a_timeout_have_their_own_codes() -> None:
    def refuse(received: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=received)

    def slow_read(received: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=received)

    assert code_of(client_for(refuse), request()) == "knowledge_transport_failed"
    assert code_of(client_for(slow_read), request()) == "knowledge_timeout"


def test_the_whole_call_is_bounded_by_the_retrieval_deadline() -> None:
    async def stalled(received: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return ok_response(request())

    client = client_for(stalled, settings(retrieval_seconds=0.1, connect_timeout_seconds=0.05))
    assert code_of(client, request()) == "knowledge_timeout"


def test_one_attempt_only_no_retry_after_a_failure() -> None:
    calls: list[int] = []

    def handler(received: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, content=b"")

    assert code_of(client_for(handler), request()) == "knowledge_http_503"
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"content-type": "text/plain"}, "response_media_type_mismatch"),
        (
            {"content-type": "application/json", "content-encoding": "x-unknown"},
            "response_encoding_refused",
        ),
    ],
)
def test_the_media_type_and_the_encoding_are_checked(
    headers: dict[str, str], expected: str
) -> None:
    client = client_for(lambda received: httpx.Response(200, content=b"{}", headers=headers))
    assert code_of(client, request()) == expected


def test_the_response_size_is_bounded_before_and_while_buffering() -> None:
    small = settings(max_response_bytes=1_024)
    declared = client_for(
        lambda received: httpx.Response(
            200,
            content=b"{}",
            headers={"content-type": "application/json", "content-length": "99999"},
        ),
        small,
    )
    assert code_of(declared, request()) == "response_too_large"
    streamed = client_for(
        lambda received: httpx.Response(
            200, content=b" " * 4_096, headers={"content-type": "application/json"}
        ),
        small,
    )
    assert code_of(streamed, request()) == "response_too_large"
    empty = client_for(
        lambda received: httpx.Response(
            200, content=b"", headers={"content-type": "application/json"}
        )
    )
    assert code_of(empty, request()) == "response_empty"


def reply(content: bytes) -> Handler:
    return lambda received: httpx.Response(
        200, content=content, headers={"content-type": "application/json"}
    )


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b"[]",
        b'{"contract_version": "concept-retrieval-v1"}',
        b'{"job_id": "a", "job_id": "a"}',
        b'{"seconds": NaN}',
        b'{"seconds": Infinity}',
    ],
)
def test_a_malformed_body_is_a_closed_invalid_response(content: bytes) -> None:
    assert code_of(client_for(reply(content)), request()) == "response_invalid"


def test_duplicate_keys_in_a_valid_looking_response_are_refused() -> None:
    item = request()
    text = canonical_response_bytes(ConceptRetrievalResponse.model_validate(answer_for(item)))
    duplicated = text[:-1] + b',"seconds":0.2}'
    assert code_of(client_for(reply(duplicated)), item) == "response_invalid"


IDENTITY_FIELDS = (
    "snapshot_id",
    "catalogue_sha256",
    "embedder_identity_sha256",
    "reranker_identity_sha256",
    "restorer_identity_sha256",
    "profile_sha256",
)
IDENTITY = {field: ("rev-1" if field == "snapshot_id" else SHA) for field in IDENTITY_FIELDS}


def ok_body(item: ConceptRetrievalRequest, **changes: Any) -> bytes:
    payload = answer_for(item, status="ok", failure=None, identity=IDENTITY)
    return json.dumps({**payload, **changes}).encode()


def test_an_ok_reply_with_a_complete_identity_is_accepted() -> None:
    item = request()
    assert run(client_for(reply(ok_body(item))), item).identity is not None


@pytest.mark.parametrize(
    "identity",
    [
        pytest.param(None, id="null"),
        pytest.param({}, id="empty"),
        pytest.param("deadbeef", id="not-an-object"),
        *[
            pytest.param({k: v for k, v in IDENTITY.items() if k != field}, id=f"no-{field}")
            for field in IDENTITY_FIELDS
        ],
        *[
            pytest.param({**IDENTITY, field: ""}, id=f"empty-{field}")
            for field in IDENTITY_FIELDS
            if field != "snapshot_id"
        ],
        pytest.param({**IDENTITY, "profile_sha256": "A" * 64}, id="upper-case-digest"),
        pytest.param({**IDENTITY, "catalogue_sha256": "a" * 63}, id="short-digest"),
        pytest.param({**IDENTITY, "extra": SHA}, id="unknown-field"),
    ],
)
def test_an_ok_reply_without_a_complete_identity_is_unbound_never_empty_but_trusted(
    identity: Any,
) -> None:
    item = request()
    body = ok_body(item, identity=identity)
    assert code_of(client_for(reply(body)), item) == IDENTITY_UNBOUND


def test_a_missing_identity_key_is_unbound_and_another_defect_stays_invalid() -> None:
    item = request()
    payload = json.loads(ok_body(item))
    del payload["identity"]
    assert code_of(client_for(reply(json.dumps(payload).encode())), item) == IDENTITY_UNBOUND
    # A complete identity with another defect is a plain invalid response, not an unbound one.
    assert code_of(client_for(reply(ok_body(item, seconds=-1.0))), item) == "response_invalid"
    # A failed reply may carry no identity: that is its normal shape.
    assert run(client_for(reply(json.dumps(answer_for(item)).encode())), item).identity is None


def test_another_contract_version_is_named() -> None:
    item = request()
    body = json.dumps({**answer_for(item), "contract_version": "concept-retrieval-v2"})
    assert code_of(client_for(reply(body.encode())), item) == "contract_version_unsupported"


def test_a_response_for_another_job_or_another_request_is_refused() -> None:
    item = request()
    other_job = ConceptRetrievalResponse.model_validate(answer_for(item, job_id="job-2"))
    assert (
        code_of(client_for(reply(canonical_response_bytes(other_job))), item)
        == "response_job_mismatch"
    )
    other_digest = ConceptRetrievalResponse.model_validate(answer_for(item, request_sha256=SHA))
    assert (
        code_of(client_for(reply(canonical_response_bytes(other_digest))), item)
        == "response_request_mismatch"
    )


def test_a_response_for_the_same_job_but_another_text_is_refused() -> None:
    sent = request(text="the text that was sent")
    echoed = request(text="a different text")
    body = canonical_response_bytes(ConceptRetrievalResponse.model_validate(answer_for(echoed)))
    assert code_of(client_for(reply(body)), sent) == "response_request_mismatch"


def test_a_non_request_argument_is_refused() -> None:
    client = client_for(reply(b"{}"))
    with pytest.raises(ConceptRetrievalClientError) as caught:
        asyncio.run(client.retrieve({"job_id": "x"}))  # type: ignore[arg-type]
    assert caught.value.code == "request_invalid"


def test_the_settings_refuse_a_bad_origin_a_foreign_key_path_and_a_long_connect_timeout() -> None:
    with pytest.raises(ValueError, match="explicit approval"):
        settings(base_url="http://example.com:8090")
    with pytest.raises(ValueError, match="origin"):
        settings(base_url="http://127.0.0.1:8090/path")
    with pytest.raises(ValueError, match=r"\.secrets"):
        settings(api_key_file="keys/concept.key")
    with pytest.raises(ValueError, match="connect timeout"):
        settings(connect_timeout_seconds=3.0, retrieval_seconds=2.0)
    with pytest.raises(ValueError, match="every setting"):
        MergedConceptClientSettings.model_validate({"base_url": "http://127.0.0.1:8090"})
    with pytest.raises(ValueError):
        settings(max_response_bytes=10)
