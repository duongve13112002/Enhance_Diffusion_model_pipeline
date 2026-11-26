"""The HTTP door answers an over-budget prompt with a named 422, never 500 (decisions 731, 589).

``correction.service.max_prompt_characters`` is enforced in ``CorrectionRuntime.submit``; the
refusal is a client error of the request, so the jobs door maps it to 422
``correction_prompt_budget_exceeded`` on both submit routes, before any durable write and
without recording a background failure.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from test_correction_jobs_api import api_limits, authorize, metadata
from test_correction_runtime import composed_runtime, png_bytes

from image_correction.correction_jobs_api import create_correction_jobs_app

BUDGET = 4_096
CODE = "correction_prompt_budget_exceeded"


async def _post(
    project_tmp: Path, route: str, *, original: str | None, enhanced: str | None
) -> tuple[httpx.Response, object, int, list[str]]:
    runtime = composed_runtime(project_tmp)
    runtime._settings = replace(runtime._settings, max_prompt_characters=BUDGET)
    failures: list[str] = []
    real = runtime.record_background_failure
    runtime.record_background_failure = lambda job_id: (  # type: ignore[method-assign]
        failures.append(job_id),
        real(job_id),
    )[1]
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda _submission, _source: None,  # type: ignore[arg-type,return-value]
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    source = png_bytes()
    payload = json.loads(metadata(source, "door-budget-1"))
    if route.endswith("/edit-jobs"):
        payload["request"]["edit_job"] = "edit-v1"
    if original is not None:
        payload["request"]["original_prompt"] = original
    if enhanced is not None:
        payload["request"]["enhanced_prompt"] = enhanced
    before = runtime.store._max_seen_generation
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                route,
                headers={"x-actor": "actor-1"},
                files={
                    "metadata": (
                        "metadata.json",
                        json.dumps(payload).encode(),
                        "application/json",
                    ),
                    "source": ("source.png", source, "image/png"),
                },
            )
        return response, runtime.store, before, failures
    finally:
        await runtime.close()


@pytest.mark.parametrize("route", ["/v1/correction/jobs", "/v1/correction/edit-jobs"])
@pytest.mark.parametrize(
    ("original", "enhanced"),
    [("x" * (BUDGET + 1), None), ("cat", "y" * (BUDGET + 1))],
    ids=["original_prompt", "enhanced_prompt"],
)
@pytest.mark.asyncio
async def test_an_over_budget_prompt_is_a_named_422_before_any_write(
    project_tmp: Path, route: str, original: str, enhanced: str | None
) -> None:
    response, store, before, failures = await _post(
        project_tmp, route, original=original, enhanced=enhanced
    )
    assert response.status_code == 422, response.text
    assert response.json() == {"error": CODE}
    assert store._max_seen_generation == before
    assert failures == []


@pytest.mark.asyncio
async def test_a_prompt_inside_the_budget_is_not_refused_by_the_door(project_tmp: Path) -> None:
    response, _store, _before, _failures = await _post(
        project_tmp, "/v1/correction/jobs", original="x" * BUDGET, enhanced="y" * BUDGET
    )
    assert response.json() != {"error": CODE}
    assert response.status_code != 500
