"""E11 (R3-ALWAYS-IMAGE B6, R-261): more references than allowed is refused by name before work.

One test per flow. A refusal creates no job and calls no stage; the boundary one below it is
admitted, so the bound is the configured value, not a constant in source.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from test_correction_jobs_api import api_limits, authorize, metadata
from test_correction_runtime import composed_runtime, png_bytes

from image_correction.correction_jobs_api import create_correction_jobs_app
from tests.config_factories import make_correction_api_limits
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_jobs_api import build_app, client_for, limits
from tests.unit.test_generation_request_images import (
    IMAGE_A,
    IMAGE_B,
    IMAGE_C,
    PNG,
    WEBP,
    declare,
    send,
)
from tests.unit.test_generation_request_images import metadata as generation_metadata
from tests.unit.test_generation_request_v2 import ALL


def _references_form() -> list[tuple[str, str, bytes]]:
    images = ((IMAGE_A, PNG), (IMAGE_B, PNG), (IMAGE_C, WEBP))
    head = generation_metadata({"user_references": [declare(data, kind) for data, kind in images]})
    return [
        head,
        *((f"user_reference-{index}", kind, data) for index, (data, kind) in enumerate(images)),
    ]


@pytest.mark.parametrize(("max_parts", "expected"), [(3, 413), (4, 202)])
@pytest.mark.asyncio
async def test_e11_generation_refuses_too_many_reference_parts_before_any_job(
    tmp_path: Path, max_parts: int, expected: int
) -> None:
    """The metadata part plus three references is four parts: a listener bound of three refuses
    by name (no job, no stage call), a bound of four admits the same request."""

    service, stages, store = make_service(tmp_path, request_capabilities=ALL)
    # E1 admission (not decision 497): user references need a generator that takes references,
    # else `user_references_unsupported_by_generator`; the double names one so only the part
    # bound decides here.
    stages.reference_family = "qwen_image"
    bounded = limits(
        multipart=make_correction_api_limits(max_metadata_bytes=4096, max_parts=max_parts)
    )
    async with client_for(build_app(service, bounded)) as client:
        response = await send(client, _references_form())
    assert response.status_code == expected
    if expected == 413:
        assert response.json() == {"error": "generation_request_too_large"}
        assert stages.events == [] and store.count_open() == 0
    else:
        await service.wait_idle()
    await service.aclose()


@pytest.mark.parametrize(("budget", "expected"), [(1, 422), (2, 202)])
@pytest.mark.asyncio
async def test_e11_correction_refuses_references_over_the_policy_budget_before_any_job(
    project_tmp: Path, budget: int, expected: int
) -> None:
    """Two explicit references over ``policy.max_reference_images = 1`` are refused by name and
    leave the store untouched; the same request with a budget of two is accepted."""

    runtime = composed_runtime(project_tmp)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    source = png_bytes()
    document = json.loads(metadata(source, "e11-job"))
    document["request"]["explicit_reference_ids"] = ["ref-1", "ref-2"]
    document["request"]["policy"]["max_reference_images"] = budget
    before = runtime.store._max_seen_generation
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/correction/jobs",
            headers={"x-actor": "actor-1"},
            files={
                "metadata": ("metadata.json", json.dumps(document).encode(), "application/json"),
                "source": ("source.png", source, "image/png"),
            },
        )
    assert response.status_code == expected, response.text
    if expected == 422:
        assert response.json() == {"error": "correction_submission_invalid"}
        assert runtime.store._max_seen_generation == before
