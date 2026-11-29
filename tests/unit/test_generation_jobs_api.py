"""Generation HTTP routes over the scripted pipeline (labelled doubles, no model or network).

Fail-closed invariants: a closed request body (no selection, deadline or correction field), a
fixed error code for every refusal, ownership on every read, a timed-out submit still owns its
job, and a result that is not a verified pass is never reported as one.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request

from image_correction.correction_jobs_api import (
    CorrectionAuthenticationError,
    CorrectionJobsApiLimits,
)
from image_correction.generation_jobs_api import (
    DETAILS_SCHEMA,
    ROUTE_PREFIX,
    SERVICE_INFO_PATH,
    mount_generation_routes,
)
from image_correction.generation_pipeline import (
    GenerationPipelineService,
    GenerationSubmission,
    PromptOutcome,
)
from tests.config_factories import make_correction_api_limits
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, tags_ledger
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_pipeline_failures import first_candidate_misses, manual_settings

ACTOR = "dev-actor"
KEY = "key-1"
CONTRACT = "generation-jobs/2"


def limits(**updates: Any) -> CorrectionJobsApiLimits:
    values: dict[str, Any] = {
        "multipart": make_correction_api_limits(max_metadata_bytes=4096),
        "max_response_bytes": 1_000_000,
        "max_concurrent_jobs": 2,
        "max_queue_jobs": 4,
        "request_timeout_seconds": 5.0,
        "shutdown_timeout_seconds": 2.0,
        "allowed_origins": (),
        "trusted_gateway_required": False,
        "development_actor_id": ACTOR,
    }
    values.update(updates)
    return CorrectionJobsApiLimits(**values)


def actor_from_header(request: Request) -> str:
    actor = request.headers.get("x-test-actor")
    if actor == "boom":
        raise RuntimeError("authorizer exploded")
    if actor == "forbidden":
        raise CorrectionAuthenticationError(403, "generation_forbidden")
    if not actor:
        raise CorrectionAuthenticationError(401, "generation_authentication_required")
    return actor


def build_app(
    service: GenerationPipelineService, api_limits: CorrectionJobsApiLimits | None = None
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    mount_generation_routes(
        app,
        service=service,
        limits=api_limits or limits(),
        authorize_request=actor_from_header,
        identity={"contract": CONTRACT},
    )
    return app


def client_for(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"x-test-actor": ACTOR},
    )


async def post(
    client: httpx.AsyncClient,
    body: Any,
    *,
    key: str | None = KEY,
    content_type: str = "application/json",
    path: str = ROUTE_PREFIX,
    headers: dict[str, str] | None = None,
    versioned: bool = True,
) -> httpx.Response:
    """POST ``body``; a submit object gets the contract's ``schema_version`` unless it names
    one or ``versioned`` is false."""

    sent = {"content-type": content_type, **(headers or {})}
    if key is not None:
        sent["idempotency-key"] = key
    if versioned and path == ROUTE_PREFIX and isinstance(body, dict):
        body = {"schema_version": CONTRACT, **body}
    content = body if isinstance(body, bytes | str) else json.dumps(body)
    return await client.post(path, content=content, headers=sent)


@pytest.mark.asyncio
async def test_submit_runs_the_job_and_get_shows_the_pass_proof(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        created = await post(client, {"prompt": PROMPT_TAGS, "n": 2})
        assert created.status_code == 202
        job_id = created.json()["job_id"]
        await service.wait_idle()
        done = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()
        assert done["state"] == "completed" and done["record"]["pass_proof"]
        assert done["record"]["result"]["passed"] is True
        replay = await post(client, {"prompt": PROMPT_TAGS, "n": 2})
        assert replay.status_code == 200 and replay.json()["job_id"] == job_id
        changed = await post(client, {"prompt": PROMPT_TAGS, "n": 1})
        assert (changed.status_code, changed.json()) == (409, {"error": "idempotency_key_reused"})
        data = await client.get(f"{ROUTE_PREFIX}/{job_id}/candidates/1")
        assert data.status_code == 200 and data.headers["content-type"] == "image/png"
        assert data.headers["cache-control"] == "no-store" and data.content.startswith(b"\x89PNG")
    assert stages.names().count("plan") == 1
    await service.aclose()


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"prompt": PROMPT_TAGS, "selection": "manual"}, 422, "generation_request_invalid"),
        (
            {"prompt": PROMPT_TAGS, "correction": {"mode": "auto"}},
            422,
            "generation_request_invalid",
        ),
        ({"prompt": PROMPT_TAGS, "deadline_seconds": 1}, 422, "generation_request_invalid"),
        ({"prompt": 5}, 422, "generation_request_invalid"),
        ({"prompt": PROMPT_TAGS, "n": True}, 422, "generation_request_invalid"),
        ({"prompt": PROMPT_TAGS, "n": 2.0}, 422, "generation_request_invalid"),
        ({"prompt": PROMPT_TAGS, "allow_cloud": "yes"}, 422, "generation_request_invalid"),
        ({"n": 1}, 422, "generation_request_invalid"),
        ([PROMPT_TAGS], 422, "generation_request_invalid"),
        ({"prompt": PROMPT_TAGS, "n": 10_001}, 400, "n_exceeds_request_parser_bound"),
        ({"prompt": PROMPT_TAGS, "generator_id": "nope"}, 400, "generator_unknown"),
        ({"prompt": PROMPT_TAGS, "generator_id": "qwen-image-2.1"}, 503, "generator_disabled"),
        ({"prompt": PROMPT_TAGS, "seed": -1}, 400, "seed_invalid"),
        ({"prompt": PROMPT_TAGS, "enhanced_prompt": "x"}, 400, "enhanced_prompt_refused_mode_off"),
        ({"prompt": "   "}, 400, "prompt_invalid"),
    ],
)
@pytest.mark.asyncio
async def test_refused_bodies_create_no_job_and_call_no_stage(
    tmp_path: Path, body: Any, status: int, code: str
) -> None:
    service, stages, store = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await post(client, body)
    assert (response.status_code, response.json()["error"]) == (status, code)
    if code == "n_exceeds_request_parser_bound":
        assert response.json()["detail"] == "n: 10001 requested, request parser bound 10000"
    else:
        assert set(response.json()) == {"error"}
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    "raw",
    [b"", b"{", b'{"prompt": "a", "prompt": "b"}', b'{"prompt": "a", "n": NaN}', b"\xff\xfe"],
)
@pytest.mark.asyncio
async def test_malformed_json_is_refused(tmp_path: Path, raw: bytes) -> None:
    service, _, store = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await post(client, raw)
    assert response.status_code == 422 and response.json() == {
        "error": "generation_request_invalid"
    }
    assert store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_content_type_size_and_key_are_checked_before_any_work(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    body = {"prompt": PROMPT_TAGS}
    async with client_for(build_app(service)) as client:
        assert (await post(client, body, content_type="text/plain")).status_code == 415
        huge = await post(client, {"prompt": "x" * 5000})
        assert (huge.status_code, huge.json()["error"]) == (413, "generation_request_too_large")
        for key in (None, "", "bad key", "../x", "k" * 129):
            response = await post(client, body, key=key)
            assert (response.status_code, response.json()) == (
                400,
                {"error": "idempotency_key_invalid"},
            ), key
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_disabled_pipeline_answers_503_and_creates_nothing(tmp_path: Path) -> None:
    settings = pipeline_settings().model_copy(update={"enabled": False})
    service, stages, store = make_service(tmp_path, settings=settings)
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS})
    assert (response.status_code, response.json()) == (
        503,
        {"error": "generation_pipeline_disabled"},
    )
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_authentication_failures_map_to_fixed_codes_without_work(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    app = build_app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        missing = await post(client, {"prompt": PROMPT_TAGS})
        assert (missing.status_code, missing.json()) == (
            401,
            {"error": "generation_authentication_required"},
        )
        exploding = await post(client, {"prompt": PROMPT_TAGS}, headers={"x-test-actor": "boom"})
        assert exploding.status_code == 401 and "exploded" not in exploding.text
        denied = await post(client, {"prompt": PROMPT_TAGS}, headers={"x-test-actor": "forbidden"})
        assert (denied.status_code, denied.json()) == (403, {"error": "generation_forbidden"})
        assert (await client.get(f"{ROUTE_PREFIX}/gen-{'0' * 24}")).status_code == 401
        assert (await client.get(f"{ROUTE_PREFIX}/gen-{'0' * 24}/deliverable")).status_code == 401
        assert (await client.get(SERVICE_INFO_PATH)).status_code == 401
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_foreign_unknown_or_malformed_job_id_is_a_404(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
        other = {"x-test-actor": "someone-else"}
        for method, path in (
            ("GET", f"{ROUTE_PREFIX}/{job_id}"),
            ("POST", f"{ROUTE_PREFIX}/{job_id}/cancel"),
            ("POST", f"{ROUTE_PREFIX}/{job_id}/select"),
            ("GET", f"{ROUTE_PREFIX}/{job_id}/candidates/0"),
            ("GET", f"{ROUTE_PREFIX}/{job_id}/deliverable"),
            ("GET", f"{ROUTE_PREFIX}/gen-{'1' * 24}/deliverable"),
            ("GET", f"{ROUTE_PREFIX}/gen-{'1' * 24}"),
            ("GET", f"{ROUTE_PREFIX}/GEN-{'A' * 24}"),
        ):
            response = await client.request(
                method,
                path,
                headers={**other, "content-type": "application/json"},
                content=b'{"candidate_index": 0}' if path.endswith("select") else None,
            )
            assert response.status_code == 404, path
            assert response.json() == {"error": "generation_job_not_found"}, path
    await service.aclose()


@pytest.mark.asyncio
async def test_a_full_queue_answers_429(tmp_path: Path) -> None:
    settings = pipeline_settings()
    settings = settings.model_copy(
        update={
            "admission": settings.admission.model_copy(
                update={"max_concurrent_jobs": 2, "max_queue_jobs": 0}
            )
        }
    )
    stages = ScriptedStages(settings)
    gate = asyncio.Event()
    stages.on_plan = lambda _context: gate.wait()
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    async with client_for(build_app(service)) as client:
        for index in range(2):
            ok = await post(client, {"prompt": PROMPT_TAGS}, key=f"key-{index}")
            assert ok.status_code == 202
        full = await post(client, {"prompt": PROMPT_TAGS}, key="key-3")
        assert (full.status_code, full.json()) == (429, {"error": "generation_queue_full"})
        gate.set()
        await service.wait_idle()
    await service.aclose()


@pytest.mark.asyncio
async def test_cancel_a_running_job_then_a_late_cancel_is_a_409(tmp_path: Path) -> None:
    stages = ScriptedStages(pipeline_settings())
    entered = asyncio.Event()

    async def slow(_context: Any, _call: Any) -> None:
        entered.set()
        await asyncio.sleep(30)

    stages.on_generate = slow
    service, _, _ = make_service(tmp_path, stages)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await asyncio.wait_for(entered.wait(), 5)
        cancelled = await client.post(f"{ROUTE_PREFIX}/{job_id}/cancel")
        assert cancelled.status_code in (200, 202)
        await service.wait_idle()
        final = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()
        assert final["state"] == "cancelled" and final["record"].get("pass_proof") is None
        late = await client.post(f"{ROUTE_PREFIX}/{job_id}/cancel")
        assert (late.status_code, late.json()) == (409, {"error": "job_already_terminal"})
        assert stages.released == [job_id]
    await service.aclose()


@pytest.mark.asyncio
async def test_manual_selection_over_http_never_upgrades_a_verdict(tmp_path: Path) -> None:
    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))

    async def never(_seconds: float) -> None:
        await asyncio.Event().wait()

    service, _, _ = make_service(tmp_path, stages, settings=settings, sleep=never)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS, "n": 2})).json()["job_id"]
        await service.wait_idle()
        waiting = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()
        assert waiting["state"] == "awaiting_selection"
        select = f"{ROUTE_PREFIX}/{job_id}/select"
        for bad in (
            {"candidate_index": True},
            {"candidate_index": "1"},
            {"candidate_index": 1.0},
            {"candidate_index": 1, "extra": 1},
            {},
        ):
            refused = await post(client, bad, path=select, key=None)
            assert (refused.status_code, refused.json()["error"]) == (
                422,
                "generation_request_invalid",
            )
        out_of_range = await post(client, {"candidate_index": 99}, path=select, key=None)
        assert out_of_range.status_code == 400
        chosen = await post(client, {"candidate_index": 0}, path=select, key=None)
        body = chosen.json()
        assert chosen.status_code == 200 and body["state"] == "not_completed"
        assert body["record"]["result"]["passed"] is False
    await service.aclose()


@pytest.mark.asyncio
async def test_select_in_automatic_mode_is_a_409(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
        response = await post(
            client, {"candidate_index": 0}, path=f"{ROUTE_PREFIX}/{job_id}/select", key=None
        )
        assert (response.status_code, response.json()) == (
            409,
            {"error": "manual_selection_not_enabled"},
        )
    await service.aclose()


@pytest.mark.asyncio
async def test_candidate_route_checks_state_index_and_bytes(tmp_path: Path) -> None:
    stages = ScriptedStages(pipeline_settings())
    gate = asyncio.Event()
    stages.on_plan = lambda _context: gate.wait()
    service, _, _ = make_service(tmp_path, stages)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        early = await client.get(f"{ROUTE_PREFIX}/{job_id}/candidates/0")
        assert (early.status_code, early.json()) == (409, {"error": "job_has_no_result"})
        gate.set()
        await service.wait_idle()
        for index in ("x", "-1", "1.0", "0" * 5, "٣"):
            response = await client.get(f"{ROUTE_PREFIX}/{job_id}/candidates/{index}")
            assert response.status_code in (400, 404), index
        missing = await client.get(f"{ROUTE_PREFIX}/{job_id}/candidates/7")
        assert missing.status_code == 404
        good = await client.get(f"{ROUTE_PREFIX}/{job_id}/candidates/0")
        digest = hashlib.sha256(good.content).hexdigest()
        stored = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()["record"]
        assert digest in json.dumps(stored)
    await service.aclose()


@pytest.mark.asyncio
async def test_an_oversized_response_is_refused_not_truncated(tmp_path: Path) -> None:
    service, _, _ = make_service(tmp_path)
    tiny = limits(max_response_bytes=50)
    async with client_for(build_app(service, tiny)) as client:
        response = await post(client, {"prompt": PROMPT_TAGS})
        assert (response.status_code, response.json()) == (
            500,
            {"error": "generation_response_too_large"},
        )
        await service.wait_idle()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_record_over_the_response_limit_is_omitted_not_a_permanent_500(
    tmp_path: Path,
) -> None:
    """F2: a job whose record outgrew the response limit keeps a readable state and reason."""

    service, _, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        created = await post(client, {"prompt": PROMPT_TAGS, "n": 1})
        job_id = created.json()["job_id"]
        await service.wait_idle()
        full = await client.get(f"{ROUTE_PREFIX}/{job_id}")
    assert full.status_code == 200 and "pass_proof" in full.json()["record"]
    tight = limits(max_response_bytes=len(full.content) - 1)
    async with client_for(build_app(service, tight)) as client:
        without_rows = await client.get(f"{ROUTE_PREFIX}/{job_id}")
    before = full.json()["record"]
    del before["requirement_verdicts"]
    assert without_rows.status_code == 200 and without_rows.json()["record"] == before
    tight = limits(max_response_bytes=len(without_rows.content) - 1)
    async with client_for(build_app(service, tight)) as client:
        degraded = await client.get(f"{ROUTE_PREFIX}/{job_id}")
    body = degraded.json()
    assert degraded.status_code == 200
    assert body["record"] == {"record_omitted": "response_limit"}
    assert body["state"] == "completed" and body["job_id"] == job_id
    await service.aclose()


@pytest.mark.asyncio
async def test_an_over_long_prompt_is_a_413_and_creates_no_job(tmp_path: Path) -> None:
    base = pipeline_settings()
    settings = pipeline_settings(
        admission=base.admission.model_copy(update={"max_prompt_characters": 30})
    )
    service, stages, store = make_service(tmp_path, ScriptedStages(settings), settings=settings)
    async with client_for(build_app(service)) as client:
        refused = await post(client, {"prompt": "x" * 31})
        assert (refused.status_code, refused.json()) == (413, {"error": "prompt_too_long"})
    assert store.count_open() == 0 and stages.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_a_timed_out_submit_still_owns_its_job(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    real_submit = service.submit

    async def slow_submit(**kwargs: Any) -> Any:
        await asyncio.sleep(0.4)
        return await real_submit(**kwargs)

    service.submit = slow_submit  # type: ignore[method-assign]
    async with client_for(build_app(service, limits(request_timeout_seconds=0.1))) as client:
        response = await post(client, {"prompt": PROMPT_TAGS})
        assert (response.status_code, response.json()) == (
            408,
            {"error": "generation_request_timeout"},
        )
        # The shielded submit finishes after the 408. Wait until its job has run and closed:
        # `wait_idle` alone can return between the job's creation and its task registration
        # on a loaded runner (CI run 9), which left the job open when it was read.
        for _ in range(400):
            if "plan" in stages.names() and not store.count_open():
                break
            await asyncio.sleep(0.05)
        await service.wait_idle()
    service.submit = real_submit  # type: ignore[method-assign]
    job, created = await real_submit(
        actor_id=ACTOR,
        idempotency_key=KEY,
        submission=GenerationSubmission(PROMPT_TAGS),
    )
    assert not created and job.terminal
    await service.aclose()


@pytest.mark.asyncio
async def test_the_lifespan_recovers_open_jobs_and_closes_the_stages(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    now = datetime.now(UTC)
    job, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="left-over",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=now + timedelta(hours=1),
        now=now,
    )
    app = build_app(service)
    async with app.router.lifespan_context(app):
        recovered = store.get_job(job.job_id)
        assert recovered is not None and recovered.state.value == "failed"
        assert recovered.reason_code == "interrupted"
    assert stages.closed


@pytest.mark.asyncio
async def test_only_the_documented_methods_are_routed(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    job = f"{ROUTE_PREFIX}/gen-{'0' * 24}"
    async with client_for(build_app(service)) as client:
        for method, path in (
            ("GET", ROUTE_PREFIX),
            ("PUT", ROUTE_PREFIX),
            ("DELETE", job),
            ("PUT", job),
            ("GET", job + "/cancel"),
            ("GET", job + "/select"),
            ("POST", job + "/candidates/0"),
        ):
            assert (await client.request(method, path)).status_code == 405, (method, path)
        assert (await client.get(f"{ROUTE_PREFIX}/..%2fetc")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_service_info_is_the_mounted_identity_for_an_authenticated_caller(
    tmp_path: Path,
) -> None:
    service, _, _ = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        response = await client.get(SERVICE_INFO_PATH)
        assert (response.status_code, response.json()) == (200, {"contract": CONTRACT})
    await service.aclose()


@pytest.mark.asyncio
async def test_a_deliverable_exists_only_for_a_job_that_has_a_result(
    tmp_path: Path,
) -> None:
    stages = ScriptedStages(pipeline_settings())
    entered = asyncio.Event()

    async def slow(_context: Any, _call: Any) -> None:
        entered.set()
        await asyncio.sleep(30)

    stages.on_generate = slow
    service, _, _ = make_service(tmp_path, stages)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await asyncio.wait_for(entered.wait(), 5)
        running = await client.get(f"{ROUTE_PREFIX}/{job_id}/deliverable")
        assert (running.status_code, running.json()) == (409, {"error": "job_has_no_result"})
        await client.post(f"{ROUTE_PREFIX}/{job_id}/cancel")
        await service.wait_idle()
    await service.aclose()
    service, _, _ = make_service(tmp_path / "off")
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
        # R3-ALWAYS-IMAGE (S0.6, was 409 job_has_no_deliverable): a passing job without a
        # correction profile serves its candidate, labelled passed, bound to the record's digest.
        off = await client.get(f"{ROUTE_PREFIX}/{job_id}/deliverable")
        record = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()["record"]
        assert off.status_code == 200
        assert hashlib.sha256(off.content).hexdigest() == record["deliverable"]["sha256"]
        assert off.headers["x-image-status"] == "passed"
    await service.aclose()


def _scripted_text(stages: ScriptedStages, generator: str, enhanced: str | None) -> None:
    stages.prompt_override = PromptOutcome(
        generator_prompt=generator,
        enhanced_prompt=enhanced,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage={"double": True},
    )


@pytest.mark.asyncio
async def test_details_serve_the_held_text_to_the_owner_only_and_never_in_the_job_body(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path)
    _scripted_text(stages, "ZQX rewritten é\U0001f600", "ZQX enhanced")
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/details")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        ledger = tags_ledger()[1]
        assert response.json() == {
            "schema": DETAILS_SCHEMA,
            "job_id": job_id,
            "state": "completed",
            "rewritten_prompt": {
                "available": True,
                "generator_prompt": "ZQX rewritten é\U0001f600",
                "enhanced_prompt": "ZQX enhanced",
            },
            "requirements": {
                "available": True,
                "items": [
                    {
                        "id": row.id,
                        "kind": row.kind.value,
                        "text": row.text,
                        "folded_carrier": row.id in ledger.negative_carrier_ids(),
                    }
                    for row in ledger.requirements
                ],
            },
        }
        # The text is on no other route of the job.
        for path in (f"{ROUTE_PREFIX}/{job_id}", f"{ROUTE_PREFIX}/{job_id}/deliverable"):
            other = await client.get(path)
            assert b"ZQX" not in other.content, path
        # Another caller gets the 404 of an unknown job, not the text.
        stranger = await client.get(
            f"{ROUTE_PREFIX}/{job_id}/details", headers={"x-test-actor": "someone-else"}
        )
        assert (stranger.status_code, stranger.json()) == (
            404,
            {"error": "generation_job_not_found"},
        )
        assert b"ZQX" not in stranger.content
    await service.aclose()


@pytest.mark.asyncio
async def test_details_answer_not_available_after_a_restart_never_an_empty_text(
    tmp_path: Path,
) -> None:
    service, stages, store = make_service(tmp_path)
    _scripted_text(stages, "gone after restart", None)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
    await service.aclose()
    restarted, _, _ = make_service(tmp_path, store=store)
    async with client_for(build_app(restarted)) as client:
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/details")
        assert response.status_code == 200
        assert response.json()["rewritten_prompt"] == {"available": False}
        assert response.json()["requirements"] == {"available": False}
        assert b"gone after restart" not in response.content
    await restarted.aclose()


@pytest.mark.asyncio
async def test_service_omits_only_the_plan_list_at_the_response_bound(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    _scripted_text(stages, "short rewrite", None)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
    async with client_for(build_app(service, limits(max_response_bytes=300))) as client:
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/details")
        assert response.status_code == 200 and len(response.content) <= 300
        assert response.json()["rewritten_prompt"]["generator_prompt"] == "short rewrite"
        assert response.json()["requirements"] == {"available": False, "omitted": "response_limit"}
    await service.aclose()


@pytest.mark.asyncio
async def test_details_have_the_authentication_and_id_checks_of_their_neighbours(
    tmp_path: Path,
) -> None:
    service, stages, store = make_service(tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(service)), base_url="http://testserver"
    ) as client:
        path = f"{ROUTE_PREFIX}/gen-{'0' * 24}/details"
        missing = await client.get(path)
        assert (missing.status_code, missing.json()) == (
            401,
            {"error": "generation_authentication_required"},
        )
        exploding = await client.get(path, headers={"x-test-actor": "boom"})
        assert exploding.status_code == 401 and "exploded" not in exploding.text
        denied = await client.get(path, headers={"x-test-actor": "forbidden"})
        assert (denied.status_code, denied.json()) == (403, {"error": "generation_forbidden"})
        for bad in ("gen-short", f"GEN-{'A' * 24}", f"gen-{'0' * 24}x", "gen-" + "0" * 23 + "é"):
            response = await client.get(
                f"{ROUTE_PREFIX}/{bad}/details", headers={"x-test-actor": ACTOR}
            )
            assert response.status_code == 404, bad
            assert response.json() == {"error": "generation_job_not_found"}, bad
        unknown = await client.get(path, headers={"x-test-actor": ACTOR})
        assert unknown.status_code == 404
        for method in ("POST", "PUT", "DELETE"):
            refused = await client.request(method, path, headers={"x-test-actor": ACTOR})
            assert refused.status_code == 405, method
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_details_over_the_response_limit_are_refused_not_truncated(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    _scripted_text(stages, "x" * 5_000, None)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
    async with client_for(build_app(service, limits(max_response_bytes=2_000))) as client:
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/details")
        assert (response.status_code, response.json()) == (
            500,
            {"error": "generation_response_too_large"},
        )
    await service.aclose()
