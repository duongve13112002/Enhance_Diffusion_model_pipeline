from __future__ import annotations

import hashlib

import httpx
import pytest

from image_correction.api import create_app
from image_correction.service_contracts import unconfigured_service_info


def request_payload() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "request_id": "request-1",
        "original_prompt": "private prompt that must not be echoed",
        "enhanced_prompt": None,
        "source_image_id": "image-1",
        "source_sha256": "a" * 64,
        "source_size": {"width": 512, "height": 512},
        "user_selections": {},
        "explicit_reference_ids": [],
        "policy": {},
        "provider_profile_id": "dev",
        "output_dir": "runs/request-1",
        "upstream_metadata": {"generator": "test-fixture"},
    }


@pytest.fixture
def transport() -> httpx.ASGITransport:
    return httpx.ASGITransport(app=create_app())


@pytest.mark.asyncio
async def test_health_endpoints_separate_liveness_from_readiness(
    transport: httpx.ASGITransport,
) -> None:
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        live = await client.get("/health/live")
        ready = await client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "live"}
    assert ready.status_code == 503
    assert ready.json() == {"status": "not_ready"}


@pytest.mark.asyncio
async def test_service_info_does_not_claim_an_unconfigured_model_exists(
    transport: httpx.ASGITransport,
) -> None:
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/v1/service-info")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["models"] == []
    assert body["liveness"]["status"] == "passed"
    assert body["readiness"]["status"] == "not_evaluated"


@pytest.mark.asyncio
async def test_contract_validation_endpoint_accepts_schema_without_contacting_model(
    transport: httpx.ASGITransport,
) -> None:
    payload = unconfigured_service_info().model_dump(mode="json")
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/contracts/service-info/validate", json=payload)

    assert response.status_code == 200
    assert response.json()["contract_version"] == "1"


@pytest.mark.asyncio
async def test_contract_validation_endpoint_rejects_invalid_service_info(
    transport: httpx.ASGITransport,
) -> None:
    payload = unconfigured_service_info().model_dump(mode="json")
    payload["status"] = "ready"
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/contracts/service-info/validate", json=payload)

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_correction_request_receipt_never_echoes_prompt(
    transport: httpx.ASGITransport,
) -> None:
    payload = request_payload()
    prompt = str(payload["original_prompt"])
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/contracts/correction-request/validate", json=payload)

    assert response.status_code == 200
    assert prompt not in response.text
    assert (
        response.json()["original_prompt_sha256"]
        == hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    )


@pytest.mark.asyncio
async def test_schema_06_uses_separate_additive_endpoint(transport: httpx.ASGITransport) -> None:
    payload = request_payload()
    prompt = str(payload["original_prompt"])
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    payload.update(
        schema_version="0.6",
        prompt_evidence={
            "original": {
                "prompt_id": "prompt-1",
                "role": "original",
                "sha256": digest,
                "content_type": "text/plain",
                "declared_format": "natural_language",
                "detected_format": "natural_language",
                "parse_status": "parsed",
                "parser_name": "image_correction.safe_prompt_parser",
                "parser_revision": "prompt-envelope-v1",
                "source_locator_count": 1,
                "diagnostic_codes": [],
            }
        },
        reference_bundle=None,
    )
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        legacy = await client.post("/v1/contracts/correction-request/validate", json=payload)
        response = await client.post(
            "/v1/contracts/correction-request-0.6/validate",
            json=payload,
        )

    assert legacy.status_code == 422
    assert response.status_code == 200
    assert response.json()["schema_version"] == "0.6"
    assert response.json()["original_prompt_sha256"] == digest
    assert prompt not in response.text


@pytest.mark.asyncio
async def test_invalid_request_error_never_echoes_prompt(
    transport: httpx.ASGITransport,
) -> None:
    payload = request_payload()
    prompt = str(payload["original_prompt"])
    payload["source_sha256"] = "invalid"
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/contracts/correction-request/validate", json=payload)

    assert response.status_code == 422
    assert prompt not in response.text
    assert "input" not in response.json()["detail"][0]


@pytest.mark.asyncio
async def test_validation_error_does_not_reflect_attacker_controlled_field_names(
    transport: httpx.ASGITransport,
) -> None:
    payload = request_payload()
    marker = "private-attacker-field-name"
    payload[marker] = "private-value"
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/v1/contracts/correction-request/validate", json=payload)

    assert response.status_code == 422
    assert marker not in response.text
    assert "private-value" not in response.text
