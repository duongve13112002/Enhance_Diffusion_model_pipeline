"""CPU-only B3 response boundary and typed service-info projection; credentials are dummy data.

The qualifier talks to a listener whose answers are untrusted text: a faulty or hostile endpoint
can echo the credential it received into headers, redirects, error bodies and ``service-info``.
These tests use test-owned, loopback-only HTTPS listeners with a generated CA that do exactly
that, and check that nothing the qualifier raises, logs above its transport or persists carries
the credential in any spelling the boundary knows. No test prints a credential.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import concurrent.futures
import contextlib
import copy
import dataclasses
import functools
import json
import logging
import secrets
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import httpx2
import openai
import pytest
import test_images_edit_qualification as served_tests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from test_b3_tls_qualifier import (
    _contexts,
)
from test_b3_tls_qualifier import (
    test_tls_runner_publishes_fresh_report_consumed_by_another_run as run_b3_runner,
)
from test_images_edit_qualification import _exercise, _probe, _record, _served_app
from test_images_edit_served_evidence import FLUX_ROUTE, _route
from wp12_tls_material import loopback_server

import image_correction.images_edit_qualification as driver
from image_correction.concurrency import ConcurrencySnapshot
from image_correction.editor_process import EditorProcessSnapshot
from image_correction.editor_service import (
    EditorBatchObservation,
    EditorBatchTiming,
    EditorServiceConfig,
)
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy, SlotGpuLeases
from image_correction.images_edit_qualification import (
    CaseTimings,
    EndpointProbe,
    ImagesEditQualificationError,
    ServiceInfoRefusedError,
    _call_edit,
    _carries_credential,
    _credential_forms,
    _openai_client,
    _service_batch_outcome,
    fetch_service_info,
    project_service_info,
    served_report_views,
)
from image_correction.images_edit_served_evidence import REPORT_NAME
from image_correction.service_boundary import load_inbound_security

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")

TRANSPORT_ROOTS = ("openai", "httpx", "httpx2", "httpcore", "httpcore2")
UNRECOGNIZED = "unrecognized_error_code"
PLACEHOLDER_ID = driver._UNRECOGNIZED_REQUEST_ID


def _spellings(key: str) -> dict[str, str]:
    """Every spelling a reflecting endpoint could use that the boundary must recognize."""

    raw = key.encode()
    percent = "".join(f"%{byte:02X}" for byte in raw)
    return {
        "literal": key,
        "reversed": key[::-1],
        "percent": percent,
        "partial_percent": percent[:30] + key[10:],
        "base64": base64.b64encode(raw).decode(),
        "urlsafe_base64": base64.urlsafe_b64encode(raw).decode().rstrip("="),
        "hex": raw.hex(),
        "bearer_base64": base64.b64encode(b"Bearer " + raw).decode(),
    }


def _assert_clean(key: str, *texts: object) -> None:
    for text in texts:
        rendered = text if isinstance(text, str) else repr(text)
        for name, spelling in _spellings(key).items():
            assert spelling not in rendered, name


def _chain(error: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    pending: list[BaseException | None] = [error]
    while pending:
        current = pending.pop()
        if current is None or any(current is item for item in seen):
            continue
        seen.append(current)
        pending.extend([current.__cause__, current.__context__])
    return seen


def _assert_chain_clean(key: str, error: BaseException) -> None:
    for item in _chain(error):
        _assert_clean(key, str(item), repr(item), item.args)


def _hostile_headers(key: str) -> dict[str, str]:
    spellings = _spellings(key)
    return {
        "x-request-id": key,
        "x-trace-token": key,
        "x-trace-percent": spellings["percent"],
        "x-trace-base64": spellings["base64"],
        "x-trace-hex": spellings["hex"],
        "x-trace-reversed": spellings["reversed"],
    }


@contextlib.contextmanager
def _tls_endpoint(
    tmp_path: Path, project_root: Path, build_app: Callable[[str], FastAPI]
) -> Iterator[tuple[EndpointProbe, str]]:
    producer, _, key = _contexts(tmp_path, project_root)
    binding, listener = _route(producer.settings.editor, FLUX_ROUTE)
    security = load_inbound_security(
        producer.project_paths,
        inbound_api_key_file=listener.service.inbound_api_key_file,
        tls=listener.service.tls,
        credential_context=producer,
    )
    with loopback_server(build_app(key), **security.uvicorn_kwargs()) as url:
        yield (
            _probe(
                url, api_key=key, tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve()
            ),
            key,
        )


def _edit(client: Any, probe: EndpointProbe) -> Any:
    return client.images.edit(
        image=("source.png", probe.source, "image/png"),
        prompt="boundary probe",
        model=probe.model,
        n=1,
    )


def _refusing_app(
    key: str, *, status: int = 503, code: str | None = None, seen: list[Any] | None = None
) -> FastAPI:
    app = FastAPI()

    @app.post("/v1/images/edits")
    async def refused(request: Request) -> JSONResponse:
        assert request.headers["authorization"] == f"Bearer {key}"
        if seen is not None:
            seen.append(request)
        reflected = key if code is None else code
        return JSONResponse(
            {"error": {"code": reflected, "message": key, "param": key}},
            status_code=status,
            headers=_hostile_headers(key),
        )

    return app


@functools.cache
def _real_info_bytes(*, batch: EditorBatchObservation | None = None) -> bytes:
    """A genuine ``service-info`` document of the real served editor app (no credential)."""

    served, managed = _served_app(_record(), window=0.0)
    if batch is not None:
        managed._recent_batches.append(batch)

    async def read() -> bytes:
        transport = httpx.ASGITransport(app=served)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return (await client.get("/v1/service-info")).content

    try:
        # A worker thread keeps this usable from inside a running server event loop.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(read())).result()
    finally:
        managed.close()


def _real_info() -> dict[str, Any]:
    return json.loads(_real_info_bytes())


def _worker(**changes: Any) -> dict[str, Any]:
    snapshot = {
        "slot": 0,
        "generation": 1,
        "generations_reaped": 1,
        "compute_child_alive": False,
        "compute_child_reaped": True,
        "cleanup_verified": True,
        "healthy": True,
        "ownership": "project_managed",
        "exit_reason": None,
        "exit_code": 0,
        "termination_escalated": False,
        "io_worker_alive": False,
        "last_startup_seconds": 1.5,
        "last_inference_seconds": 2.5,
    }
    snapshot.update(changes)
    return snapshot


def _batch(**changes: Any) -> dict[str, Any]:
    batch = {
        "slot": 0,
        "request_ids": ["images-edit-0123456789abcdef"],
        "started_monotonic": 10.0,
        "ended_monotonic": 11.5,
        "outcome": "completed",
        "admitted_monotonic": [9.5],
    }
    batch.update(changes)
    return batch


def _info_app(key: str, document: dict[str, Any], *, status: int = 200) -> FastAPI:
    app = FastAPI()

    @app.get("/v1/service-info")
    async def info(request: Request) -> JSONResponse:
        # Protocol-bound: service-info authenticates with the raw key, not a Bearer value.
        assert request.headers["authorization"] == key
        return JSONResponse(document, status_code=status, headers=_hostile_headers(key))

    return app


def test_reflected_error_reaches_the_sdk_only_as_a_fixed_projection(
    tmp_path: Path, project_root: Path
) -> None:
    seen: list[Any] = []
    with (
        _tls_endpoint(tmp_path, project_root, lambda key: _refusing_app(key, seen=seen)) as (
            probe,
            key,
        ),
        _openai_client(probe) as client,
    ):
        with pytest.raises(openai.APIStatusError) as caught:
            _edit(client, probe)
        outcome = _call_edit(client, probe, model=probe.model, mask=None, extension={})
    error = caught.value
    assert len(seen) == 2
    assert error.status_code == 503 and error.code == UNRECOGNIZED
    assert error.request_id is None
    assert set(error.response.headers) <= {"content-type", "content-length"}
    _assert_clean(
        key, str(error), repr(error), error.body, error.response.text, dict(error.response.headers)
    )
    _assert_chain_clean(key, error)
    assert outcome[:3] == (503, UNRECOGNIZED, None)


def test_allowlisted_error_code_passes_the_boundary(tmp_path: Path, project_root: Path) -> None:
    with (
        _tls_endpoint(
            tmp_path, project_root, lambda key: _refusing_app(key, status=429, code="overloaded")
        ) as (probe, _key),
        _openai_client(probe) as client,
    ):
        outcome = _call_edit(client, probe, model=probe.model, mask=None, extension={})
    assert outcome[:3] == (429, "overloaded", None)


def test_unparseable_and_oversized_error_bodies_become_the_sentinel() -> None:
    fixed = json.loads(driver._refused_error_body(b"\xff not json"))
    assert fixed == {"error": {"code": UNRECOGNIZED, "message": driver._REFUSED_ERROR_MESSAGE}}
    huge = json.dumps({"error": {"code": "overloaded"}}).encode() + b" " * 70_000
    assert json.loads(driver._refused_error_body(huge))["error"]["code"] == UNRECOGNIZED
    # Excess nesting is a typed refusal (R3-D depth bound), never a parsed or sentinel body.
    deep = b"[" * 20_000 + b"]" * 20_000
    with pytest.raises(driver.ServiceInfoRefusedError, match="nesting"):
        driver._refused_error_body(deep)
    for hostile in (b'{"error": "overloaded"}', b'{"error": {"code": 7}}', b"[]", b"null"):
        assert json.loads(driver._refused_error_body(hostile))["error"]["code"] == UNRECOGNIZED
    kept = json.loads(driver._refused_error_body(b'{"error": {"code": "mask_invalid"}}'))
    assert kept["error"]["code"] == "mask_invalid"


@pytest.mark.parametrize(
    "kind",
    [
        "plain",
        "literal",
        "reversed",
        "percent",
        "partial_percent",
        "base64",
        "urlsafe_base64",
        "hex",
        "bearer_base64",
        "space",
        "too_long",
        "empty",
    ],
)
def test_success_response_head_is_reduced_to_the_allowlist(
    tmp_path: Path, project_root: Path, kind: str
) -> None:
    producer, _, key = _contexts(tmp_path, project_root)
    binding, _ = _route(producer.settings.editor, FLUX_ROUTE)
    probe = _probe(
        "https://127.0.0.1:8443",
        api_key=key,
        tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve(),
    )
    request_id = {
        "plain": "req-0123.ABC_def",
        "space": "not an id",
        "too_long": "a" * 129,
        "empty": "",
    }.get(kind, _spellings(key).get(kind, ""))

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={
                "x-request-id": request_id,
                "set-cookie": f"session={key}",
                "x-trace-token": key,
                "location": key,
                "content-type": "application/json",
            },
            json={"created": 0, "data": []},
            request=request,
        )

    with _openai_client(probe, _inner_transport=httpx2.MockTransport(handler)) as client:
        raw = client.images.with_raw_response.edit(
            image=("source.png", probe.source, "image/png"),
            prompt="boundary probe",
            model=probe.model,
            n=1,
        )
    names = {name.lower() for name in raw.headers}
    assert names <= {"x-request-id", "content-type", "content-length", "content-encoding"}
    expected = request_id if kind == "plain" else PLACEHOLDER_ID
    assert raw.headers["x-request-id"] == expected
    _assert_clean(key, dict(raw.headers))


@pytest.mark.parametrize(
    "headers",
    [
        {"content-type": "KEY"},
        {"content-type": "text/plain; boundary=x y z"},
        {"content-type": "application/json", "content-encoding": "KEY"},
        {"content-type": "application/json", "content-encoding": "rot13"},
        # The clients ask for identity; a compressed body would be decoded above the boundary.
        {"content-type": "application/json", "content-encoding": "gzip"},
        {"content-type": "application/json", "content-encoding": "deflate"},
    ],
)
def test_malformed_forwarded_headers_are_a_fixed_transport_refusal(
    tmp_path: Path, project_root: Path, headers: dict[str, str]
) -> None:
    producer, _, key = _contexts(tmp_path, project_root)
    binding, _ = _route(producer.settings.editor, FLUX_ROUTE)
    probe = _probe(
        "https://127.0.0.1:8443",
        api_key=key,
        tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve(),
    )
    sent = {name: value.replace("KEY", key) for name, value in headers.items()}

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers=sent, content=b"{}", request=request)

    with (
        _openai_client(probe, _inner_transport=httpx2.MockTransport(handler)) as client,
        pytest.raises(openai.APIConnectionError) as caught,
    ):
        _edit(client, probe)
    messages = [str(item) for item in _chain(caught.value)]
    assert driver._MALFORMED_RESPONSE in messages
    _assert_chain_clean(key, caught.value)


def test_a_malformed_http_response_is_a_fixed_refusal_without_the_library_error(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A protocol error can quote the bytes the endpoint sent; none of it may be kept."""

    producer, _, key = _contexts(tmp_path, project_root)
    binding, _ = _route(producer.settings.editor, FLUX_ROUTE)
    probe = _probe(
        "https://127.0.0.1:8443",
        api_key=key,
        tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve(),
    )

    def sdk_handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.RemoteProtocolError(f"illegal header value {key}", request=request)

    with (
        _openai_client(probe, _inner_transport=httpx2.MockTransport(sdk_handler)) as client,
        pytest.raises(openai.APIConnectionError) as sdk_refused,
    ):
        _edit(client, probe)
    assert driver._MALFORMED_RESPONSE in [str(item) for item in _chain(sdk_refused.value)]
    assert not any(
        isinstance(item, httpx2.ProtocolError) and key in str(item)
        for item in _chain(sdk_refused.value)
    )
    _assert_chain_clean(key, sdk_refused.value)

    def info_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError(f"illegal header value {key}", request=request)

    # A keyed service-info read uses the owned transport; the seam replaces that wire.
    monkeypatch.setattr(
        driver, "_owned_https_transport", lambda *_, **__: httpx.MockTransport(info_handler)
    )
    with pytest.raises(httpx.TransportError) as info_refused:
        fetch_service_info(probe.base_url, 5, probe=probe)
    assert str(info_refused.value) == driver._MALFORMED_RESPONSE
    assert info_refused.value.__cause__ is None and info_refused.value.__context__ is None
    _assert_chain_clean(key, info_refused.value)


def test_sdk_redirect_is_a_fixed_refusal_without_a_credential_bearing_cause(
    tmp_path: Path, project_root: Path
) -> None:
    def build(key: str) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/images/edits")
        async def moved() -> RedirectResponse:
            return RedirectResponse(f"/{key}", status_code=302, headers=_hostile_headers(key))

        return app

    with (
        _tls_endpoint(tmp_path, project_root, build) as (probe, key),
        _openai_client(probe) as client,
    ):
        with pytest.raises(openai.APIConnectionError) as caught:
            _edit(client, probe)
        with pytest.raises(openai.APIConnectionError):
            _call_edit(client, probe, model=probe.model, mask=None, extension={})
    chain = _chain(caught.value)
    assert driver._REDIRECT_REFUSED in [str(item) for item in chain]
    assert not any(
        isinstance(item, httpx2.HTTPStatusError | openai.APIStatusError) for item in chain
    )
    _assert_chain_clean(key, caught.value)


def test_service_info_redirect_is_a_fixed_refusal_without_cause_or_context(
    tmp_path: Path, project_root: Path
) -> None:
    def build(key: str) -> FastAPI:
        app = FastAPI()

        @app.get("/v1/service-info")
        async def moved() -> RedirectResponse:
            return RedirectResponse(f"/{key}", status_code=302, headers=_hostile_headers(key))

        return app

    with (
        _tls_endpoint(tmp_path, project_root, build) as (probe, key),
        pytest.raises(httpx.TransportError) as caught,
    ):
        fetch_service_info(probe.base_url, 5, probe=probe)
    assert str(caught.value) == driver._REDIRECT_REFUSED
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    _assert_chain_clean(key, caught.value)


@pytest.mark.parametrize("status", [401, 404, 500, 503])
def test_service_info_error_status_is_a_fixed_refusal(
    tmp_path: Path, project_root: Path, status: int
) -> None:
    with (
        _tls_endpoint(
            tmp_path, project_root, lambda key: _info_app(key, {"detail": key}, status=status)
        ) as (probe, key),
        pytest.raises(httpx.TransportError) as caught,
    ):
        fetch_service_info(probe.base_url, 5, probe=probe)
    assert str(caught.value) == f"the endpoint answered HTTP {status}"
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    _assert_chain_clean(key, caught.value)


def test_service_info_with_hostile_headers_returns_only_the_typed_projection(
    tmp_path: Path, project_root: Path
) -> None:
    with _tls_endpoint(tmp_path, project_root, lambda key: _info_app(key, _real_info())) as (
        probe,
        key,
    ):
        result = fetch_service_info(probe.base_url, 5, probe=probe)
    assert set(result) == {
        "status",
        "model_resident",
        "capabilities",
        "capacity",
        "active_endpoint_requests",
        "concurrency",
        "gpu_lease",
        "lifecycle",
        "images_edit",
        "recent_batches",
    }
    _assert_clean(key, json.dumps(result))


@pytest.mark.parametrize("reflected", [True, False])
def test_service_info_that_is_not_json_or_too_large_is_refused_with_fixed_text(
    tmp_path: Path, project_root: Path, reflected: bool
) -> None:
    def build(key: str) -> FastAPI:
        app = FastAPI()

        @app.get("/v1/service-info")
        async def broken() -> Any:
            from fastapi.responses import PlainTextResponse

            text = key if reflected else "not json"
            return PlainTextResponse(text, media_type="application/json")

        return app

    # A body that carries the key never passes the boundary; since Attempt 6 a keyed body that
    # is not one JSON document is refused there too. Both are fixed texts without a cause or
    # context.
    with (
        _tls_endpoint(tmp_path, project_root, build) as (probe, key),
        pytest.raises(httpx.TransportError) as caught,
    ):
        fetch_service_info(probe.base_url, 5, probe=probe)
    assert str(caught.value) == (
        driver._REFLECTED_RESPONSE if reflected else driver._MALFORMED_RESPONSE
    )
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    _assert_chain_clean(key, caught.value)


def test_a_loopback_response_with_a_reflected_content_type_is_refused_for_service_info(
    tmp_path: Path, project_root: Path
) -> None:
    def build(key: str) -> FastAPI:
        app = FastAPI()

        @app.get("/v1/service-info")
        async def reflected() -> JSONResponse:
            return JSONResponse(_real_info(), media_type=key)

        return app

    with (
        _tls_endpoint(tmp_path, project_root, build) as (probe, key),
        pytest.raises(httpx.TransportError) as caught,
    ):
        fetch_service_info(probe.base_url, 5, probe=probe)
    assert str(caught.value) == driver._MALFORMED_RESPONSE
    _assert_chain_clean(key, caught.value)


def test_loggers_above_the_boundary_see_only_the_sanitised_head(
    tmp_path: Path, project_root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for name in ("openai", "httpx", "httpx2"):
        caplog.set_level(logging.DEBUG, logger=name)
    with (
        _tls_endpoint(tmp_path, project_root, lambda key: _refusing_app(key)) as (probe, key),
        _openai_client(probe) as client,
        pytest.raises(openai.APIStatusError),
    ):
        _edit(client, probe)
    with _tls_endpoint(
        tmp_path / "info", project_root, lambda key: _info_app(key, _real_info())
    ) as (info_probe, info_key):
        fetch_service_info(info_probe.base_url, 5, probe=info_probe)

    def success(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, headers={"x-request-id": key}, json={"created": 0, "data": []}, request=request
        )

    with _openai_client(probe, _inner_transport=httpx2.MockTransport(success)) as client:
        client.images.with_raw_response.edit(
            image=("source.png", probe.source, "image/png"),
            prompt="boundary probe",
            model=probe.model,
            n=1,
        ).parse()
    records = [
        record
        for record in caplog.records
        if record.name.partition(".")[0] in ("openai", "httpx", "httpx2")
    ]
    assert any(record.name.startswith("openai") for record in records)
    # Positive control: the SDK logs the request ID it read, which is already the placeholder.
    assert any(record.getMessage() == f"request_id: {PLACEHOLDER_ID}" for record in records)
    for record in records:
        _assert_clean(key, record.getMessage(), record.__dict__)
        _assert_clean(info_key, record.getMessage(), record.__dict__)


def test_the_qualifier_changes_no_process_wide_logging_state_while_requests_run(
    tmp_path: Path, project_root: Path
) -> None:
    factory = logging.getLogRecordFactory()
    openai_logger = logging.getLogger("openai")
    levels = {name: logging.getLogger(name).level for name in TRANSPORT_ROOTS}
    observed: list[bool] = []
    unrelated = logging.getLogger(f"httpx.b3-unrelated.{secrets.token_hex(4)}")
    operator = logging.getLogger(f"openai.b3-operator.{secrets.token_hex(4)}")
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    unrelated.setLevel(logging.INFO)
    unrelated.propagate = False
    unrelated.addHandler(Collect())
    operator.setLevel(logging.DEBUG)
    original_level = openai_logger.level
    openai_logger.setLevel(logging.DEBUG)

    def build(key: str) -> FastAPI:
        app = _refusing_app(key)
        info = _info_app(key, _real_info())

        @app.get("/v1/service-info")
        async def inspect_state(request: Request) -> Any:
            # Another thread (the listener's) observes the process while a request is in flight:
            # it must see the original record factory and unchanged levels, keep logging at INFO
            # and may change an operator level that the qualifier must not overwrite.
            observed.append(
                logging.getLogRecordFactory() is factory
                and openai_logger.level == logging.DEBUG
                and all(
                    logging.getLogger(name).level == levels[name]
                    for name in TRANSPORT_ROOTS
                    if name != "openai"
                )
            )
            unrelated.info("unrelated request completed")
            operator.setLevel(logging.ERROR)
            return await info.routes[-1].endpoint(request)

        return app

    try:
        with _tls_endpoint(tmp_path, project_root, build) as (probe, _):
            fetch_service_info(probe.base_url, 5, probe=probe)
        assert observed == [True]
        assert [record.getMessage() for record in records] == ["unrelated request completed"]
        assert operator.level == logging.ERROR
        assert logging.getLogRecordFactory() is factory
        assert openai_logger.level == logging.DEBUG
    finally:
        openai_logger.setLevel(original_level)
        unrelated.handlers.clear()
    assert {name: logging.getLogger(name).level for name in TRANSPORT_ROOTS} == levels


def test_a_record_factory_replaced_during_a_request_cannot_expose_the_head(
    tmp_path: Path, project_root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The boundary does not depend on any logging state: a foreign factory changes nothing."""

    original = logging.getLogRecordFactory()

    def foreign(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = original(*args, **kwargs)
        record.request_id = "structured"
        return record

    caplog.set_level(logging.DEBUG, logger="openai")
    logging.setLogRecordFactory(foreign)
    try:
        with (
            _tls_endpoint(tmp_path, project_root, lambda key: _refusing_app(key)) as (probe, key),
            _openai_client(probe) as client,
            pytest.raises(openai.APIStatusError),
        ):
            _edit(client, probe)
    finally:
        logging.setLogRecordFactory(original)
    assert any(record.name.startswith("openai") for record in caplog.records)
    for record in caplog.records:
        _assert_clean(key, record.getMessage(), record.__dict__)


def test_the_qualifier_module_only_reads_logging_state() -> None:
    """The boundary replaces process-wide logging control; no mutation may come back unnoticed."""

    tree = ast.parse(Path(driver.__file__).read_text(encoding="utf-8"))
    logging_attributes = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "logging"
    }
    assert logging_attributes <= {"root", "getLogger", "DEBUG"}
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not called & {
        "setLogRecordFactory",
        "setLevel",
        "addFilter",
        "removeFilter",
        "addHandler",
        "removeHandler",
        "disable",
        "basicConfig",
        "captureWarnings",
    }
    imported = {
        alias.name.partition(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert "traceback" not in imported


@contextlib.contextmanager
def _logger_level(name: str, level: int) -> Iterator[logging.Logger]:
    logger = logging.getLogger(name)
    previous = logger.level
    logger.setLevel(level)
    try:
        yield logger
    finally:
        logger.setLevel(previous)


@pytest.mark.parametrize("logger_name", ["httpcore", "httpcore2", "httpcore2.http11"])
def test_a_keyed_run_refuses_to_send_while_pool_tracing_would_log_the_response_head(
    tmp_path: Path, project_root: Path, logger_name: str
) -> None:
    """DEBUG traces of the pool libraries run below the boundary and show the raw head."""

    seen: list[Any] = []
    with (
        _tls_endpoint(tmp_path, project_root, lambda key: _refusing_app(key, seen=seen)) as (
            probe,
            key,
        ),
        _openai_client(probe) as client,
    ):
        with _logger_level(logger_name, logging.DEBUG):
            with pytest.raises(openai.APIConnectionError) as sdk_refused:
                _edit(client, probe)
            with pytest.raises(httpx.TransportError) as info_refused:
                fetch_service_info(probe.base_url, 5, probe=probe)
        assert not seen
        assert driver._TRACING_REFUSED in [str(item) for item in _chain(sdk_refused.value)]
        assert str(info_refused.value) == driver._TRACING_REFUSED
        _assert_chain_clean(key, sdk_refused.value)
        # Once the operator's level is back, the same client sends again.
        with pytest.raises(openai.APIStatusError):
            _edit(client, probe)
        assert len(seen) == 1


def test_tracing_refusal_is_read_only_and_does_not_apply_to_a_keyless_probe(
    tmp_path: Path,
) -> None:
    levels = {name: logging.getLogger(name).level for name in TRANSPORT_ROOTS}
    with _logger_level("httpcore2.http11", logging.DEBUG):
        assert driver._transport_tracing_enabled()
        probe = _probe("http://127.0.0.1:8443")
        assert driver._probe_secrets(probe) == ()
        sent: list[int] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            sent.append(1)
            return httpx2.Response(200, json={"created": 0, "data": []}, request=request)

        with _openai_client(probe, _inner_transport=httpx2.MockTransport(handler)) as client:
            assert type(client._client._transport).__name__ == "BoundaryTransport"
            client.images.with_raw_response.edit(
                image=("source.png", probe.source, "image/png"),
                prompt="keyless probe",
                model=probe.model,
                n=1,
            )
        assert sent == [1]
    assert not driver._transport_tracing_enabled()
    assert {name: logging.getLogger(name).level for name in TRANSPORT_ROOTS} == levels


def test_the_runner_refuses_to_start_a_keyed_run_while_pool_tracing_is_enabled(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        _logger_level("httpcore2.connection", logging.DEBUG),
        pytest.raises(ImagesEditQualificationError, match="transport tracing is enabled"),
    ):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert not list(tmp_path.rglob(REPORT_NAME))


def test_credential_forms_cover_the_spellings_and_embedded_base64_alignments() -> None:
    key = secrets.token_urlsafe(32)
    forms = _credential_forms((key,))
    for name, spelling in _spellings(key).items():
        assert _carries_credential(f"x {spelling} y", forms), name
    assert _carries_credential(quote(key, safe="").upper(), forms)
    assert _carries_credential(f"%41{key[:6]}%{ord(key[6]):02x}{key[7:]}", forms)
    for prefix in range(3):
        for encoder in (base64.b64encode, base64.urlsafe_b64encode):
            encoded = encoder(b"x" * prefix + b"Bearer " + key.encode() + b"tail").decode()
            assert _carries_credential(encoded, forms), (prefix, encoder.__name__)
            encoded = encoder(b"x" * prefix + key.encode() + b"yz").decode()
            assert _carries_credential(encoded, forms), (prefix, encoder.__name__)
    assert not _carries_credential("completed " + secrets.token_urlsafe(32), forms)
    assert not _carries_credential(key, ())


def test_real_service_info_projects_without_free_text_or_unknown_fields() -> None:
    key = secrets.token_urlsafe(32)
    info = _real_info()
    assert info["edit_source_orientation"] == "preserve_bytes"
    projected = project_service_info(info, secrets=(key,))
    with pytest.raises(ServiceInfoRefusedError, match="edit_source_orientation"):
        project_service_info({**info, "edit_source_orientation": "invalid"}, secrets=(key,))
    assert projected["status"] == "configured" and projected["recent_batches"] == []
    assert set(projected["lifecycle"]) == {"healthy", "cleanup_verified", "workers"}
    assert "resource_envelope" not in json.dumps(projected)
    assert projected["capabilities"]["backend_id"]
    assert projected["images_edit"]["path"] == "/v1/images/edits"
    views = served_report_views(projected, projected, secrets=(key,))
    assert set(views) == {"served", "scheduler_after", "lifecycle_after"}
    assert set(views["served"]) == {
        "capabilities",
        "capacity",
        "images_edit",
        "gpu_lease",
        "server_pid_checked",
    }


def test_typed_shapes_equal_the_services_own_dataclasses_and_snapshots(tmp_path: Path) -> None:
    """A change to a served snapshot must be an explicit change of the typed projection."""

    batch = EditorBatchObservation(
        slot=0,
        request_ids=("request-1",),
        started_monotonic=2.0,
        ended_monotonic=3.0,
        outcome="ok",
        admitted_monotonic=(1.0,),
        timing=EditorBatchTiming(queue_seconds=(1.0,), lease_wait_seconds=0.0, worker=None),
    )
    document = json.loads(_real_info_bytes(batch=batch))
    # ``edit_source_orientation`` (decision 1216) is served at the top level. The driver keeps it
    # optional, so the evidence of an older service still reads.
    assert "edit_source_orientation" in driver._INFO_OPTIONAL_KEYS
    assert set(document) == driver._INFO_REQUIRED_KEYS | {"edit_source_orientation"}
    # ``warm`` (decision 320, feecc8b9) is served under lifecycle residency, not capacity:
    # ``editor_capacity_wire`` drops it and ``edit_source_orientation`` on purpose.
    assert set(driver._INFO_CAPACITY_SPEC) == {
        item.name for item in dataclasses.fields(EditorServiceConfig)
    } - {"warm", "edit_source_orientation"}
    assert set(driver._INFO_CONCURRENCY_SPEC) == {
        item.name for item in dataclasses.fields(ConcurrencySnapshot)
    }
    assert {"slot"} | {item.name for item in dataclasses.fields(EditorProcessSnapshot)} == set(
        driver._INFO_WORKER_SPEC
    ) | driver._INFO_WORKER_DROPPED_KEYS
    (served_batch,) = document["recent_batches"]
    assert served_batch["request_ids"] == list(batch.request_ids)
    assert set(served_batch) == driver._INFO_BATCH_KEYS
    assert set(served_batch) | {"timing"} == {
        item.name for item in dataclasses.fields(EditorBatchObservation)
    }
    assert "timing" not in served_batch
    # Lifecycle ``residency`` (decision 320) is served but projected away, as the driver's own
    # shape check does.
    assert set(document["lifecycle"]) - {"residency"} == driver._INFO_LIFECYCLE_KEYS
    assert set(document["capacity"]) == set(driver._INFO_CAPACITY_SPEC)
    assert set(document["concurrency"]) == set(driver._INFO_CONCURRENCY_SPEC)
    for policy in (
        GpuLeasePolicy(mode="dedicated", directory=tmp_path, timeout_seconds=None),
        GpuLeasePolicy(mode="host_lease", directory=tmp_path, timeout_seconds=7.5),
    ):
        snapshot = SlotGpuLeases(GpuLeaseManager(policy), {0: (0,), 1: (1, 2)}).snapshot()
        assert set(snapshot) == set(driver._INFO_GPU_LEASE_SPEC) | driver._INFO_GPU_LEASE_LIST_KEYS
        wire = json.loads(json.dumps(snapshot))
        assert driver._project_gpu_lease(wire) == wire


def _mutations() -> dict[str, Callable[[dict[str, Any], str], None]]:
    def batch_request_id(document: dict[str, Any], value: str) -> None:
        document["recent_batches"] = [_batch(request_ids=[value])]

    def capability_id(document: dict[str, Any], value: str) -> None:
        document["capabilities"]["capability_id"] = value

    def unknown_key(document: dict[str, Any], value: str) -> None:
        document["reviewer_echo"] = value

    def lifecycle_key(document: dict[str, Any], value: str) -> None:
        document["lifecycle"]["reviewer_echo"] = value

    def lifecycle_ownership(document: dict[str, Any], value: str) -> None:
        document["lifecycle"]["ownership"] = value

    def worker_key(document: dict[str, Any], value: str) -> None:
        document["lifecycle"]["workers"] = [{**_worker(), "reviewer_echo": value}]

    def images_edit_model(document: dict[str, Any], value: str) -> None:
        document["images_edit"]["model"] = value

    def images_edit_field(document: dict[str, Any], value: str) -> None:
        document["images_edit"]["extension_fields"] = [value]

    def images_edit_unknown_key(document: dict[str, Any], value: str) -> None:
        document["images_edit"]["reviewer_echo"] = value

    def schema(document: dict[str, Any], value: str) -> None:
        document["service"] = value

    def status(document: dict[str, Any], value: str) -> None:
        document["status"] = value

    def capacity_mode(document: dict[str, Any], value: str) -> None:
        document["capacity"]["reference_overflow_mode"] = value

    def lease(document: dict[str, Any], value: str) -> None:
        document["gpu_lease"] = {"mode": value}

    return {
        "batch_request_id": batch_request_id,
        "capability_id": capability_id,
        "unknown_key": unknown_key,
        "lifecycle_key": lifecycle_key,
        "lifecycle_ownership": lifecycle_ownership,
        "worker_key": worker_key,
        "images_edit_model": images_edit_model,
        "images_edit_field": images_edit_field,
        "images_edit_unknown_key": images_edit_unknown_key,
        "schema": schema,
        "status": status,
        "capacity_mode": capacity_mode,
        "lease": lease,
    }


@pytest.mark.parametrize("mutation", sorted(_mutations()))
@pytest.mark.parametrize("spelling", sorted(_spellings("seed-for-names")))
def test_a_reflected_credential_in_any_field_or_spelling_is_refused_with_fixed_text(
    mutation: str, spelling: str
) -> None:
    key = secrets.token_urlsafe(32)
    document = _real_info()
    _mutations()[mutation](document, _spellings(key)[spelling])
    with pytest.raises(ServiceInfoRefusedError) as caught:
        project_service_info(document, secrets=(key,))
    assert str(caught.value).startswith("service-info ") and str(caught.value).endswith(
        " is invalid"
    )
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    _assert_chain_clean(key, caught.value)


def test_free_text_fields_are_typed_then_dropped_never_persisted() -> None:
    key = secrets.token_urlsafe(32)
    document = _real_info()
    document["lifecycle"]["workers"] = [_worker(ownership=key, exit_reason=key)]
    document["lifecycle"]["resource_envelope"] = {"host": key, key: [key]}
    projected = project_service_info(document, secrets=(key,))
    _assert_clean(key, json.dumps(projected))
    assert set(projected["lifecycle"]["workers"][0]) == set(driver._INFO_WORKER_SPEC)
    for field in ("ownership", "exit_reason"):
        broken = _real_info()
        broken["lifecycle"]["workers"] = [_worker(**{field: 5})]
        with pytest.raises(ServiceInfoRefusedError):
            project_service_info(broken, secrets=(key,))


def test_service_info_kinds_and_bounds_are_enforced() -> None:
    cases: list[Callable[[dict[str, Any]], None]] = [
        lambda d: d.update(model_resident=1),
        lambda d: d.update(active_endpoint_requests=-1),
        lambda d: d.update(active_endpoint_requests=True),
        lambda d: d["concurrency"].update(admitted=1.5),
        lambda d: d["concurrency"].update(admitted=1 << 70),
        lambda d: d["capacity"].update(batch_window_seconds=float("inf")),
        lambda d: d["capacity"].update(batch_window_seconds=-1),
        lambda d: d["capacity"].update(max_batch_size="2"),
        lambda d: d["capacity"].pop("max_batch_size"),
        lambda d: d.update(server_pid=0.5),
        lambda d: d.update(reference_max_concurrent_requests="1"),
        lambda d: d.update(recent_batches={}),
        lambda d: d.update(recent_batches=[_batch(request_ids=[])]),
        lambda d: d.update(recent_batches=[_batch(request_ids=["bad id"])]),
        lambda d: d.update(recent_batches=[_batch(outcome=7)]),
        lambda d: d.update(recent_batches=[_batch(started_monotonic=True)]),
        lambda d: d.update(recent_batches=[_batch(admitted_monotonic=["1"])]),
        lambda d: d.update(recent_batches=[{**_batch(), "extra": 1}]),
        lambda d: d["lifecycle"].update(workers=[_worker(slot="0")]),
        lambda d: d["lifecycle"].update(workers=[_worker(healthy="yes")]),
        lambda d: d["lifecycle"].update(workers=[_worker(last_inference_seconds=float("nan"))]),
        lambda d: d["lifecycle"].update(healthy=None),
        lambda d: d.update(gpu_lease={"mode": "dedicated"}),
        lambda d: d.update(images_edit={"path": "/v1/images/edits"}),
        lambda d: d.update(images_edit=7),
        lambda d: d["capabilities"].update(max_concurrent_requests=0),
        lambda d: d["capabilities"].update(unexpected=1),
        lambda d: d.update(schema_version="0.2"),
        lambda d: d.update(request_schema_versions=["9"]),
        lambda d: d.pop("status"),
    ]
    for mutate in cases:
        document = _real_info()
        mutate(document)
        with pytest.raises(ServiceInfoRefusedError):
            project_service_info(document)
    with pytest.raises(ServiceInfoRefusedError):
        project_service_info([])  # type: ignore[arg-type]


def test_batch_and_worker_timings_survive_the_projection() -> None:
    document = _real_info()
    document["recent_batches"] = [_batch(outcome="runtime_failed")]
    document["lifecycle"]["workers"] = [_worker()]
    projected = project_service_info(document)
    observed = CaseTimings().observe(projected)
    assert observed["batches"] == [
        {
            "size": 1,
            "outcome": "runtime_failed",
            "batch_seconds": 1.5,
            "admission_to_start_seconds": [0.5],
        }
    ]
    assert observed["worker_timings"][0]["inference_seconds"] == 2.5


def test_service_batch_outcome_keeps_only_fixed_protocol_values() -> None:
    key = secrets.token_urlsafe(48)
    for kept in ("completed", "failed", "cleanup_failed", "runtime_failed", "unsupported_runtime"):
        assert _service_batch_outcome(kept) == kept
    assert _service_batch_outcome(None) is None
    for reflected in (key, "", "Completed", "completed ", f"completed{key}", 7, ["completed"]):
        assert _service_batch_outcome(reflected) == "unrecognized_batch_outcome"
    document = _real_info()
    document["recent_batches"] = [_batch(outcome=key)]
    projected = project_service_info(document)
    assert projected["recent_batches"][0]["outcome"] == "unrecognized_batch_outcome"
    _assert_clean(key, json.dumps(projected))


def test_report_views_refuse_anything_the_projection_did_not_keep() -> None:
    key = secrets.token_urlsafe(32)
    base = project_service_info(_real_info(), secrets=(key,))
    echo = "".join(f"%{byte:02X}" for byte in key.encode())
    for section in ("lifecycle", "concurrency"):
        after = copy.deepcopy(base)
        after[section]["reviewer_echo"] = echo
        with pytest.raises(ServiceInfoRefusedError):
            served_report_views(base, after, secrets=(key,))
    before = copy.deepcopy(base)
    before["capacity"]["reviewer_echo"] = echo
    with pytest.raises(ServiceInfoRefusedError):
        served_report_views(before, base, secrets=(key,))
    worker = copy.deepcopy(base)
    worker["lifecycle"]["workers"] = [{**_worker(), "reviewer_echo": echo}]
    with pytest.raises(ServiceInfoRefusedError):
        served_report_views(base, worker, secrets=(key,))
    lease = copy.deepcopy(base)
    lease["gpu_lease"] = {"mode": "dedicated", "reviewer_echo": echo}
    with pytest.raises(ServiceInfoRefusedError):
        served_report_views(lease, base, secrets=(key,))
    carried = copy.deepcopy(base)
    carried["capabilities"]["capability_id"] = echo
    with pytest.raises(ServiceInfoRefusedError):
        served_report_views(carried, base, secrets=(key,))


def test_reflected_outcome_never_enters_exercise_cases_or_rounds(tmp_path: Path) -> None:
    """The runner records the fixed sentinel for a listener that reflects the key as outcome."""

    key = secrets.token_urlsafe(48)

    def reflect(call: int, info: dict[str, Any]) -> dict[str, Any]:
        for batch in info.get("recent_batches", ()):
            if len(batch["request_ids"]) == 1:
                batch["outcome"] = key
        return info

    result, _ = _exercise(tmp_path, window=0.5, fetch_hook=reflect)
    recorded = json.dumps([result.cases, [dataclasses.asdict(item) for item in result.rounds]])
    assert key not in recorded
    outcomes = [batch["outcome"] for case in result.cases for batch in case.get("batches", ())]
    assert "unrecognized_batch_outcome" in outcomes


def _failure_records(root: Path) -> list[Path]:
    return sorted(root.rglob(driver.FAILURE_NAME))


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_refuses_a_percent_encoded_echo_on_the_wire(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sol A3: the served lifecycle echoes the key percent-encoded; no report may hold it."""

    keys: list[str] = []
    original = served_tests._served_app

    def echoing(record: dict[str, Any], **options: Any) -> tuple[Any, Any]:
        served, managed = original(record, **options)
        key = options["authorization_value"]
        keys.append(key)
        lifecycle = managed.lifecycle_snapshot

        def snapshot() -> dict[str, Any]:
            result = lifecycle()
            result["reviewer_echo"] = "".join(f"%{byte:02X}" for byte in key.encode())
            return result

        managed.lifecycle_snapshot = snapshot
        return served, managed

    monkeypatch.setattr(served_tests, "_served_app", echoing)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert keys
    assert not list(tmp_path.rglob(REPORT_NAME))
    (failure,) = _failure_records(tmp_path)
    text = failure.read_text(encoding="utf-8")
    _assert_clean(keys[0], text)
    assert json.loads(text)["error_reason"] == "editor-serve readiness expired"


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_refuses_a_fetch_that_returns_more_than_the_projection(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defense in depth: a replaced fetch cannot widen what the report persists."""

    fetch = driver.fetch_service_info
    echoes: list[str] = []

    def widened(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = fetch(*args, **kwargs)
        echo = "".join(f"%{byte:02X}" for byte in kwargs["probe"].api_key.encode())
        echoes.append(echo)
        result["lifecycle"]["reviewer_echo"] = echo
        return result

    monkeypatch.setattr(driver, "fetch_service_info", widened)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert echoes
    assert not list(tmp_path.rglob(REPORT_NAME))
    (failure,) = _failure_records(tmp_path)
    text = failure.read_text(encoding="utf-8")
    assert echoes[0] not in text
    assert json.loads(text)["error_reason"] == "service-info lifecycle is invalid"


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_names_a_permanent_projection_refusal_instead_of_timing_out(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-QUAL-SIGNALS: a complete document of the wrong shape ends the readiness wait."""

    calls: list[int] = []

    def refused(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        calls.append(1)
        driver._refuse("signals")

    monkeypatch.setattr(driver, "fetch_service_info", refused)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert len(calls) == 1
    (failure,) = _failure_records(tmp_path)
    assert json.loads(failure.read_text(encoding="utf-8"))["error_reason"] == (
        "service-info signals is invalid"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_still_waits_through_a_transient_service_info_refusal(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-200 answer of a starting listener is retried until the document is readable."""

    fetch = driver.fetch_service_info
    calls: list[int] = []

    def starting(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise driver.ServiceInfoRefusedError("service-info is invalid")
        return fetch(*args, **kwargs)

    monkeypatch.setattr(driver, "fetch_service_info", starting)
    run_b3_runner(tmp_path, project_root, monkeypatch)
    assert len(calls) > 1


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_never_writes_a_report_carrying_the_credential(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Last line of defense: whatever reaches the report is scanned for every spelling."""

    views = driver.served_report_views
    keys: list[str] = []

    def widened(
        before: dict[str, Any], after: dict[str, Any], *, secrets: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        result = views(before, after, secrets=secrets)
        if secrets:
            keys.append(secrets[0])
            result["served"]["note"] = base64.urlsafe_b64encode(secrets[0].encode()).decode()
        return result

    monkeypatch.setattr(driver, "served_report_views", widened)
    with pytest.raises(ImagesEditQualificationError, match="would carry the credential"):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert keys
    assert not list(tmp_path.rglob(REPORT_NAME))


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_the_real_runner_never_writes_a_failure_record_carrying_the_credential(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure whose fixed-type message holds the key in any spelling leaves no record."""

    keys: list[str] = []

    def reflecting(*args: Any, **kwargs: Any) -> dict[str, Any]:
        key = kwargs["probe"].api_key
        keys.append(key)
        raise ImagesEditQualificationError(
            "listener said " + base64.urlsafe_b64encode(key.encode()).decode()
        )

    monkeypatch.setattr(driver, "fetch_service_info", reflecting)
    with pytest.raises(ImagesEditQualificationError, match="would carry the credential"):
        run_b3_runner(tmp_path, project_root, monkeypatch)
    assert keys
    assert not list(tmp_path.rglob(REPORT_NAME))
    assert not _failure_records(tmp_path)


def test_a_report_carrying_the_credential_in_any_spelling_is_never_written() -> None:
    key = secrets.token_urlsafe(32)
    for _name, spelling in _spellings(key).items():
        with pytest.raises(ImagesEditQualificationError, match="would carry the credential"):
            driver._checked_json({"note": f"value {spelling}"}, (key,))
    assert driver._checked_json({"note": "clean"}, (key,)).endswith(b"\n")
    assert driver._checked_json({"note": key}, ()).endswith(b"\n")


def test_a_keyless_probe_uses_the_same_boundary_without_credential_forms() -> None:
    probe = _probe("http://127.0.0.1:8443")
    assert probe.tls_ca_bundle is None
    with _openai_client(probe) as client:
        transport = client._client._transport
        assert type(transport).__name__ == "BoundaryTransport"
    assert driver._probe_secrets(probe) == ()
