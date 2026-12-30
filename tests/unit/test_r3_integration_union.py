"""A2 x depth union regressions; all services and credentials are labelled CPU doubles."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from image_correction import json_depth
from image_correction.embedding_families import EMBEDDING_IDENTITY_REQUEST_HEADER
from image_correction.knowledge_api import KnowledgeApiError
from image_correction.knowledge_auto_bundles import (
    SERVICE_PRINCIPAL_ID,
    AutoBundleError,
    AutoBundleRequest,
    snapshot_asset,
    snapshot_authorization,
)
from image_correction.knowledge_production import _snapshot_selection
from image_correction.openai_embeddings import _OfficialAsyncEmbeddingTransport
from tests.unit import test_embedding_role_header as wire
from tests.unit import test_embedding_server_gemma2 as embedding
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_auto_bundles as bundles


def _forbidden_parser(*args: object, **kwargs: object) -> None:
    raise AssertionError("recursive parser was reached before the depth guard")


@pytest.mark.parametrize("helper", [snapshot_asset, snapshot_authorization, _snapshot_selection])
def test_snapshot_union_refuses_depth_before_recursive_parser(helper, monkeypatch) -> None:
    """ATK-DEPTH-02/03, ATK-FAIL-02: corrupt snapshot bytes precede rights lookup."""
    record = bundles._record("deep")
    record = record.model_copy(update={"evidence_document": "[" * 65 + "0" + "]" * 65})
    monkeypatch.setattr(json_depth.json, "loads", _forbidden_parser)
    with pytest.raises((AutoBundleError, KnowledgeApiError)) as caught:
        if helper is _snapshot_selection:
            helper(record, record.candidate)
        else:
            helper(record)
    assert caught.value.code == "evidence_not_current"
    assert caught.value.status_code == (422 if helper is _snapshot_selection else 409)


@pytest.mark.parametrize(
    "body",
    [
        b"[" * 33 + b"0" + b"]" * 33,
        '{"x":1}'.encode("utf-16"),
        b'{"keywords":['
        + b",".join([b"{}"] * 257)
        + b'],"nested":'
        + b"[" * 32
        + b"0"
        + b"]" * 32
        + b"}",
    ],
)
def test_auto_bundle_ingress_is_bounded_before_service(
    body: bytes, project_tmp: Path, monkeypatch
) -> None:
    """ATK-DEPTH-01, ATK-NEG-03, ATK-UNI-02: refuse before semantic processing."""
    double = service._RecordingAutoService()
    store = service.api_fixture._store(project_tmp, project_tmp)
    _, app = service._auto_app(double, store=store)
    monkeypatch.setattr(AutoBundleRequest, "model_validate_json", _forbidden_parser)
    with TestClient(app) as client:
        response = client.post(
            "/knowledge-v1/auto-bundles",
            content=body,
            headers={**service.SERVICE_HEADERS, "Content-Type": "application/json"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert double.calls == []


def test_embedding_depth_and_identity_union(
    project_root: Path, project_tmp: Path, monkeypatch
) -> None:
    """ATK-ID-02 / ATK-DEPTH-04: identity opt-in retains the depth boundary."""
    from image_correction.embedding_server import EmbeddingHttpRequest

    composition, _factory = embedding._compose(project_root, project_tmp)
    monkeypatch.setattr(EmbeddingHttpRequest, "model_validate_json", _forbidden_parser)
    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            content=b"[" * 33 + b"0" + b"]" * 33,
            headers={EMBEDDING_IDENTITY_REQUEST_HEADER: "0.2", "Content-Type": "application/json"},
        )
        assert response.status_code == 422


@pytest.mark.parametrize("target", ["bundle", "sidecar"])
async def test_stored_auto_bundle_depth_maps_to_integrity_error(
    target: str,
    project_root: Path,
    project_tmp: Path,
) -> None:
    """ATK-ID-03 / ATK-FAIL-01: valid file hashes cannot waive stored-depth bounds."""
    async with service._service(project_root, project_tmp) as env:
        bundle = await env.service.freeze_auto_bundle(
            service._request(), principal_id=SERVICE_PRINCIPAL_ID
        )
        path = env.service._auto_bundle_path(bundle.bundle_id)
        sidecar_path = env.service._auto_bundle_file_path(bundle.bundle_id)
        deep = b"[" * 65 + b"0" + b"]" * 65
        if target == "sidecar":
            sidecar_path.write_bytes(deep)
        else:
            path.write_bytes(deep)
            sidecar = json.loads(sidecar_path.read_bytes())
            sidecar.update(byte_size=len(deep), sha256=hashlib.sha256(deep).hexdigest())
            sidecar_path.write_bytes(json.dumps(sidecar).encode())
        _, app = service._auto_app(env.service, store=env.store)
        async with service._async_client(app) as client:
            response = await client.get(
                f"/knowledge-v1/auto-bundles/{bundle.bundle_id}", headers=service.SERVICE_HEADERS
            )
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "auto_bundle_invalid"


async def test_external_service_info_depth_guard_precedes_recursive_parser(monkeypatch) -> None:
    """DV2 service-info adds a bounded wire parser while retaining duplicate-field refusal."""
    transport = _OfficialAsyncEmbeddingTransport(wire._config(), lambda: wire.SECRET)
    await transport._http_client.aclose()
    transport._http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"[" * 33 + b"0" + b"]" * 33)
        )
    )
    monkeypatch.setattr(json_depth.json, "loads", _forbidden_parser)
    try:
        with pytest.raises(json_depth.JsonDepthError):
            await transport.get_service_info()
    finally:
        await transport.close()


@given(depth=st.integers(min_value=2, max_value=70))
def test_snapshot_union_depth_limit_property(depth: int) -> None:
    """The shared stored ceiling admits valid shallow documents and refuses deeper ones."""
    record = bundles._record("property")
    # The index joins the candidate's own assertion; the shared double leaves the evidence empty.
    document = json.loads(record.evidence_document)
    assertion_id, selector = record.candidate.source_assertion_id, "page=1"
    document["asset"]["assertion_ids"] = [assertion_id]
    document["evidence"] = [{"assertion": {"assertion_id": assertion_id, "selector": selector}}]
    payload = json.dumps(document)[:-1] + ',"nested":' + "[" * (depth - 1)
    payload += "0" + "]" * (depth - 1) + "}"
    candidate = record.candidate.model_copy(update={"selector": selector})
    record = record.model_copy(update={"evidence_document": payload, "candidate": candidate})
    if depth > json_depth.MAX_STORED_JSON_DEPTH:
        with pytest.raises(KnowledgeApiError) as caught:
            _snapshot_selection(record, record.candidate)
        assert (caught.value.status_code, caught.value.code) == (422, "evidence_not_current")
    else:
        assert _snapshot_selection(record, record.candidate).asset.asset_id == "asset-property"
