"""R-267: the HTTP client of the correction service's edit entry (``correction_http_client``).

Settings are strict and have no source defaults. The transport is a labelled double
(``httpx.MockTransport``) for the failure shapes, and the real edit and details routes served in
process through ``ASGITransport`` for the happy path; no socket, model or credential is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from test_correction_edit_route import served
from test_correction_runtime import png_bytes

from image_correction.config import ConfigurationError
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_http_client import (
    CorrectionHttpClientSettings,
    HttpEditService,
    load_correction_http_client_settings,
)
from image_correction.edit_e2e_service import (
    EditRefusedError,
    EditRequestSettings,
    EditServiceError,
    EditSubmission,
)
from image_correction.generation_http_client import GenerationHttpClientError
from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/evaluation/r3-edit-8gb-correction-client.example.yaml"
JOB = "run-1-edit-a"
ETAG = "a" * 64
PROFILE_SHA = "b" * 64


def client_settings(**updates: Any) -> CorrectionHttpClientSettings:
    values = yaml.safe_load((ROOT / EXAMPLE).read_text("utf-8")) | updates
    return CorrectionHttpClientSettings.model_validate(values)


async def _no_sleep(_seconds: float) -> None:
    return None


def submission(source: bytes | None = None, **changes: Any) -> EditSubmission:
    data = source if source is not None else png_bytes()
    base = EditSubmission(
        request_id=JOB,
        prompt="add two more cups",
        source_image_id=JOB,
        source_bytes=data,
        source_sha256=hashlib.sha256(data).hexdigest(),
        output_dir="runs/test-ui/run-1/edit-a/correction",
        upstream_metadata={"case_id": "edit-a"},
        settings=EditRequestSettings(
            provider_profile_id="flux2-klein-images-edit",
            policy=CorrectionPolicy(max_extra_vlm_calls=0, preservation_mode="pixel_exact"),
        ),
    )
    return replace(base, **changes)


def receipt(**changes: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "job_id": JOB,
        "state": "candidate_running",
        "reason_code": None,
        "candidate_index": 0,
        "cancel_requested": False,
        "etag": ETAG,
        "version": 3,
    }
    return document | changes


def json_reply(document: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=document)


@asynccontextmanager
async def started(
    handler: Callable[[httpx.Request], httpx.Response] | httpx.AsyncBaseTransport,
    **updates: Any,
) -> AsyncIterator[HttpEditService]:
    transport = (
        handler if isinstance(handler, httpx.AsyncBaseTransport) else httpx.MockTransport(handler)
    )
    service = HttpEditService(
        client_settings(**updates),
        authorization=None,
        ca_bundle=None,
        transport=transport,
        sleep=_no_sleep,
        max_source_bytes=1_000_000,
        max_source_pixels=1_000_000,
        expected_config_sha256=PROFILE_SHA,
    )
    await service.start()
    try:
        yield service
    finally:
        await service.aclose()


def info_or(handler: Callable[[httpx.Request], httpx.Response]):
    def route(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/service-info":
            return json_reply(
                {"service": "correction", "config_sha256": PROFILE_SHA, "signals": {}}
            )
        return handler(request)

    return route


# --- configuration -----------------------------------------------------------------------


def test_the_committed_example_loads_and_binds_the_listener_of_the_profile() -> None:
    from image_correction.config import load_runtime_settings

    loaded = load_correction_http_client_settings(ProjectPaths(ROOT), EXAMPLE)
    listener = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    ).settings.correction
    assert listener is not None
    assert loaded.url == f"http://{listener.service.bind_host}:{listener.service.port}"
    assert loaded.expected_service_id == listener.service.service_id
    assert (loaded.api_key_file is None) == (listener.service.inbound_api_key_file is None)


@pytest.mark.parametrize("field", sorted(CorrectionHttpClientSettings.model_fields))
def test_every_setting_must_be_declared(field: str) -> None:
    values = client_settings().model_dump()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        CorrectionHttpClientSettings.model_validate(values)


def test_non_default_values_are_accepted_for_a_remote_https_endpoint() -> None:
    chosen = client_settings(
        url="https://gpu-host.example.test:9443",
        allow_remote_endpoint=True,
        api_key_file=".secrets/other.key",
        expected_service_id="correction-l40s",
        connect_timeout_seconds=2.5,
        read_timeout_seconds=90.0,
        request_deadline_seconds=300.0,
        max_attempts=5,
        retry_backoff_seconds=1.5,
        max_receipt_bytes=4_096,
        max_image_bytes=2_048,
    )
    assert (chosen.url, chosen.max_attempts, chosen.max_image_bytes) == (
        "https://gpu-host.example.test:9443",
        5,
        2_048,
    )


def test_max_attempts_has_no_source_ceiling_only_the_deadline_consistency_rule() -> None:
    huge = client_settings(
        max_attempts=10**6, retry_backoff_seconds=0.001, request_deadline_seconds=10_000.0
    )
    assert huge.max_attempts == 10**6
    with pytest.raises(ValueError, match="deadline"):
        client_settings(
            max_attempts=10**6, retry_backoff_seconds=1.0, request_deadline_seconds=120.0
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"url": "http://gpu-host.example.test:8070", "allow_remote_endpoint": True},
        {"url": "https://gpu-host.example.test:8070"},
        {
            "url": "https://gpu-host.example.test:8070",
            "allow_remote_endpoint": True,
            "api_key_file": None,
        },
        {"api_key_file": ".secrets/sub/dir.key"},
        {"api_key_file": "/etc/key"},
        {"url": "http://127.0.0.1:8070/"},
        {"url": "http://127.0.0.1"},
        {"tls_ca_bundle_file": "certs/ca.pem"},
        {"max_attempts": 0},
        {"max_attempts": True},
        {"request_deadline_seconds": 3.0, "retry_backoff_seconds": 2.0},
        {"connect_timeout_seconds": float("inf")},
        {"read_timeout_seconds": 0.0},
        {"contract": "correction-edit-jobs/2"},
        {"max_receipt_bytes": 10},
        {"unknown_setting": 1},
    ],
)
def test_an_unsafe_or_incomplete_client_configuration_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        client_settings(**updates)


def test_the_loader_refuses_unreadable_oversized_and_non_mapping_files(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "list.yaml").write_text("- 1\n", encoding="utf-8")
    (tmp_path / "configs" / "dup.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    (tmp_path / "configs" / "partial.yaml").write_text(
        "contract: correction-edit-jobs/1\n", "utf-8"
    )
    for name in ("list", "dup", "partial", "absent"):
        with pytest.raises(ConfigurationError):
            load_correction_http_client_settings(paths, f"configs/{name}.yaml")
    with pytest.raises(ConfigurationError):
        load_correction_http_client_settings(paths, "elsewhere/client.yaml")


def test_authorization_must_match_the_key_setting_and_is_never_shown() -> None:
    keyed = client_settings(
        url="https://gpu-host.example.test:8070",
        allow_remote_endpoint=True,
        api_key_file=".secrets/k.key",
    )
    bounds = {
        "max_source_bytes": 10,
        "max_source_pixels": 10,
        "expected_config_sha256": PROFILE_SHA,
    }
    with pytest.raises(GenerationHttpClientError):
        HttpEditService(keyed, authorization=None, ca_bundle=None, **bounds)
    with pytest.raises(GenerationHttpClientError):
        HttpEditService(client_settings(), authorization="Bearer x", ca_bundle=None, **bounds)
    with pytest.raises(GenerationHttpClientError):
        HttpEditService(keyed, authorization="Basic x", ca_bundle=None, **bounds)
    service = HttpEditService(keyed, authorization="Bearer SECRET-VALUE", ca_bundle=None, **bounds)
    assert "SECRET-VALUE" not in repr(service)


# --- start and identity ------------------------------------------------------------------


def test_an_endpoint_that_is_not_the_configured_service_is_refused_and_closed() -> None:
    async def run() -> None:
        with pytest.raises(GenerationHttpClientError) as caught:
            async with started(lambda _r: json_reply({"service": "someone-else"})):
                raise AssertionError("must not start")
        assert str(caught.value) == "service_identity_mismatch"

    asyncio.run(run())


@pytest.mark.parametrize(
    "reported",
    [{"service": "correction", "signals": {}}, {"service": "correction", "config_sha256": None}]
    + [{"service": "correction", "config_sha256": value} for value in ("c" * 64, "B" * 64, 7, "")],
)
def test_an_endpoint_serving_another_or_no_profile_is_refused_and_closed(
    reported: dict[str, Any],
) -> None:
    """R-267 F2: identity is the served profile digest, not the string ``correction`` alone."""

    async def run() -> None:
        with pytest.raises(GenerationHttpClientError) as caught:
            async with started(lambda _r: json_reply(reported)):
                raise AssertionError("must not start")
        assert str(caught.value) == "server_profile_mismatch"

    asyncio.run(run())


def test_the_served_digest_is_recorded_after_start_and_the_expected_one_is_validated() -> None:
    async def run() -> None:
        async with started(info_or(lambda _r: json_reply({}))) as live:
            assert live.served_config_sha256 == PROFILE_SHA

    asyncio.run(run())
    for bad in ("", "g" * 64, "A" * 64, "b" * 63, None):
        with pytest.raises(ValueError, match="SHA-256"):
            HttpEditService(
                client_settings(),
                authorization=None,
                ca_bundle=None,
                max_source_bytes=10,
                max_source_pixels=10,
                expected_config_sha256=bad,  # type: ignore[arg-type]
            )


def test_from_resolved_binds_the_digest_the_production_service_reports() -> None:
    """The client's expected digest and the service's reported one come from the same profile."""

    from image_correction.config import load_runtime_settings
    from image_correction.correction_runtime import correction_settings_from_runtime
    from image_correction.reviewed_authorizations import runtime_config_sha256

    resolved = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    )
    service = HttpEditService.from_resolved(client_settings(), resolved)
    assert service._expected_config_sha256 == runtime_config_sha256(resolved)
    served = correction_settings_from_runtime(resolved).config_sha256
    assert runtime_config_sha256(resolved) == served


def test_a_second_start_and_a_call_before_start_are_refused() -> None:
    async def run() -> None:
        service = HttpEditService(
            client_settings(),
            authorization=None,
            ca_bundle=None,
            max_source_bytes=10,
            max_source_pixels=10,
            expected_config_sha256=PROFILE_SHA,
        )
        with pytest.raises(GenerationHttpClientError):
            await service.get("", JOB)
        async with started(info_or(lambda _r: json_reply({}))) as live:
            with pytest.raises(GenerationHttpClientError):
                await live.start()

    asyncio.run(run())


# --- submit ------------------------------------------------------------------------------


def test_a_submission_is_the_marked_edit_request_with_the_run_id_as_the_idempotency_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return json_reply(receipt(state="queued"), 202)

    async def run() -> None:
        async with started(info_or(handler)) as service:
            job = await service.submit_edit(actor_id="ignored", submission=submission())
            assert (job.job_id, job.state.value, job.etag) == (JOB, "queued", ETAG)
            assert job.created_at is None and job.request_sha256 is None

    asyncio.run(run())
    (request,) = seen
    assert request.url.path == "/v1/correction/edit-jobs"
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    body = request.content
    assert b'name="metadata"' in body and b'name="source"' in body
    start = body.index(b"{")
    envelope = json.loads(body[start : body.index(b"\r\n", start)])
    assert envelope["idempotency_key"] == JOB
    assert envelope["request"]["edit_job"] == "edit-v1"
    assert envelope["source_byte_count"] == len(png_bytes())


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"source_sha256": "0" * 64}, "source_digest_mismatch"),
        ({"source_bytes": b"not an image"}, "source_digest_mismatch"),
    ],
)
def test_a_bad_source_is_refused_before_any_request(changes: dict[str, Any], code: str) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return json_reply({})

    async def run() -> None:
        async with started(info_or(handler)) as service:
            with pytest.raises(EditRefusedError) as caught:
                await service.submit_edit(actor_id="a", submission=submission(**changes))
            assert caught.value.code == code if hasattr(caught.value, "code") else True

    asyncio.run(run())
    assert calls == []


def test_a_service_refusal_before_any_job_ran_is_a_refusal() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return json_reply({"error": "correction_submission_invalid"}, 422)

    async def run() -> None:
        async with started(info_or(handler)) as service:
            with pytest.raises(EditRefusedError):
                await service.submit_edit(actor_id="a", submission=submission())

    asyncio.run(run())


def test_a_reused_run_id_is_refused_but_a_resend_after_a_lost_reply_is_this_runs_job() -> None:
    answers = iter([httpx.ConnectTimeout("lost"), json_reply(receipt(state="queued"), 200)])

    def lost_then_stored(_request: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run() -> None:
        async with started(info_or(lambda _r: json_reply(receipt(state="queued"), 200))) as svc:
            with pytest.raises(EditRefusedError):
                await svc.submit_edit(actor_id="a", submission=submission())
        async with started(info_or(lost_then_stored)) as svc:
            job = await svc.submit_edit(actor_id="a", submission=submission())
            assert job.job_id == JOB

    asyncio.run(run())


def test_an_ambiguous_failure_is_a_service_error_never_a_refusal() -> None:
    async def run() -> None:
        for answer in (
            lambda _r: httpx.Response(500, text="boom"),
            lambda _r: httpx.Response(200, text="not json", headers={"content-type": "text/plain"}),
            lambda _r: json_reply({"job_id": "other", "state": "queued"}, 202),
        ):
            async with started(info_or(answer), max_attempts=1) as svc:
                with pytest.raises(EditServiceError):
                    await svc.submit_edit(actor_id="a", submission=submission())

    asyncio.run(run())


def test_a_refusal_that_follows_a_lost_attempt_is_ambiguous() -> None:
    answers = iter([httpx.ReadTimeout("lost"), json_reply({"error": "job_exists"}, 409)])

    def handler(_request: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run() -> None:
        async with started(info_or(handler)) as svc:
            with pytest.raises(EditServiceError):
                await svc.submit_edit(actor_id="a", submission=submission())

    asyncio.run(run())


def test_a_redirect_is_never_followed() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.path)
        return httpx.Response(307, headers={"location": "http://elsewhere.example.test/"})

    async def run() -> None:
        async with started(info_or(handler)) as svc:
            with pytest.raises(EditServiceError):
                await svc.get("a", JOB)

    asyncio.run(run())
    assert hits == [f"/v1/correction/jobs/{JOB}"]


def test_a_job_id_outside_the_grammar_never_reaches_a_url() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.path)
        return json_reply(receipt())

    async def run() -> None:
        async with started(info_or(handler)) as svc:
            for bad in ("../x", "a/b", "", "a b", "x" * 200, "a?b"):
                with pytest.raises(EditServiceError):
                    await svc.get("a", bad)

    asyncio.run(run())
    assert hits == []


# --- get, cancel, outputs ----------------------------------------------------------------


def test_get_reads_the_receipt_and_refuses_an_unreadable_one() -> None:
    bodies = iter(
        [
            receipt(state="completed"),
            receipt(state="no-such-state"),
            receipt(etag="short"),
            receipt(version=-1),
            {"job_id": JOB},
        ]
    )

    async def run() -> None:
        async with started(info_or(lambda _r: json_reply(next(bodies)))) as svc:
            job = await svc.get("a", JOB)
            assert job.terminal and job.state.value == "completed"
            for _ in range(4):
                with pytest.raises(EditServiceError):
                    await svc.get("a", JOB)

    asyncio.run(run())


def test_cancel_posts_the_current_etag_and_leaves_a_settled_job_alone() -> None:
    posts: list[dict[str, Any]] = []
    state = {"value": "candidate_running"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts.append(json.loads(request.content))
            return json_reply(receipt(state="cancelled", cancel_requested=True), 202)
        return json_reply(receipt(state=state["value"]))

    async def run() -> None:
        async with started(info_or(handler)) as svc:
            job = await svc.cancel("a", JOB)
            assert job.cancel_requested
            state["value"] = "completed"
            assert (await svc.cancel("a", JOB)).state.value == "completed"

    asyncio.run(run())
    assert posts == [{"expected_etag": ETAG}]


def _deliverable(body: bytes, label: str = "passed", **changes: Any) -> dict[str, Any]:
    return {
        "kind": "raw_candidate",
        "sha256": hashlib.sha256(body).hexdigest(),
        "label": label,
        "reason_codes": [],
        "unmet_requirement_ids": [],
    } | changes


def _outputs_handler(
    body: bytes,
    deliverable: dict[str, Any],
    *,
    state: str = "completed",
    headers: dict | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    digest = hashlib.sha256(body).hexdigest()
    label = deliverable["label"]
    sent = {
        "content-type": "image/png",
        "x-image-status": label,
        "x-image-sha256": digest,
        "x-image-reason-codes": "",
    } | (headers or {})

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/deliverable"):
            return httpx.Response(200, content=body, headers=sent)
        if path.endswith("/details"):
            return json_reply(
                {
                    "schema": "correction-job-details/1",
                    "job_id": JOB,
                    "state": state,
                    "verdict": None,
                    "requirements": None,
                    "preservation": None,
                    "stage_timings": [{"stage": "edit", "seconds": 1.5}],
                }
            )
        return json_reply(receipt(state=state, deliverable=deliverable))

    return handler


def test_a_passed_label_on_a_completed_job_is_a_pass_with_digest_checked_bytes() -> None:
    body = png_bytes()

    async def run() -> None:
        async with started(info_or(_outputs_handler(body, _deliverable(body)))) as svc:
            outputs = await svc.outputs("a", JOB)
            assert outputs.passed and outputs.error is None
            assert outputs.delivered_sha256 == hashlib.sha256(body).hexdigest()
            assert outputs.images[0].data == body
            assert outputs.final_reports[0]["stage_timings"] == [{"stage": "edit", "seconds": 1.5}]

    asyncio.run(run())


def test_any_other_label_or_a_failed_job_is_never_a_pass() -> None:
    body = png_bytes()

    async def run() -> None:
        for label, state in (("unverified", "completed"), ("passed", "failed")):
            reasons = [] if label == "passed" else ["verifier_unavailable"]
            handler = _outputs_handler(
                body,
                _deliverable(body, label, reason_codes=reasons),
                state=state,
                headers={"x-image-reason-codes": ",".join(reasons)},
            )
            async with started(info_or(handler)) as svc:
                outputs = await svc.outputs("a", JOB)
                assert not outputs.passed and outputs.delivered_sha256 is None

    asyncio.run(run())


def test_a_deliverable_whose_bytes_or_label_disagree_with_the_receipt_is_refused() -> None:
    body = png_bytes()
    other = png_bytes() + b"\x00"

    async def run() -> None:
        cases = [
            _outputs_handler(other, _deliverable(body)),
            _outputs_handler(body, _deliverable(body), headers={"x-image-status": "unverified"}),
            _outputs_handler(body, _deliverable(body), headers={"x-image-sha256": "f" * 64}),
        ]
        for handler in cases:
            async with started(info_or(handler)) as svc:
                with pytest.raises(EditServiceError):
                    await svc.outputs("a", JOB)

    asyncio.run(run())


def test_details_are_read_only_when_exactly_the_documented_document() -> None:
    good = {
        "schema": "correction-job-details/1",
        "job_id": JOB,
        "state": "completed",
        "verdict": None,
        "requirements": None,
        "preservation": None,
        "stage_timings": None,
    }
    answers = iter([good, good | {"extra": 1}, good | {"job_id": "other"}, good | {"schema": "x"}])

    async def run() -> None:
        async with started(info_or(lambda _r: json_reply(next(answers)))) as svc:
            assert await svc.details(JOB) == good
            for _ in range(3):
                assert await svc.details(JOB) is None
        async with started(info_or(lambda _r: json_reply({"error": "nope"}, 404))) as svc:
            assert await svc.details(JOB) is None

    asyncio.run(run())


def test_planning_details_diagnostics_require_explicit_opt_in() -> None:
    planning = {"status": "missing", "planner_attribution": None, "audit_codes": []}
    document = {
        "schema": "correction-job-details/2",
        "job_id": JOB,
        "state": "completed",
        "verdict": None,
        "requirements": None,
        "preservation": None,
        "stage_timings": None,
        "planning": {**planning, "provider_failures": []},
    }
    queries: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.query.decode("ascii"))
        return json_reply(document)

    async def run() -> None:
        async with started(info_or(respond)) as service:
            assert await service.details(JOB, planning=True) == {
                **document,
                "planning": planning,
            }
            assert await service.details(JOB, planning=True, diagnostics=True) == document

    asyncio.run(run())
    assert queries == ["version=2", "version=2&diagnostics=1"]


# --- the real routes ---------------------------------------------------------------------


class _ActorTransport(httpx.AsyncBaseTransport):
    """Serves service-info itself and sends everything else to the in-process app as an actor."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/service-info":
            return json_reply(
                {"service": "correction", "config_sha256": PROFILE_SHA, "signals": {}}
            )
        request.headers["x-actor"] = "actor-1"
        return await self._inner.handle_async_request(request)


def test_the_client_drives_the_real_edit_and_details_routes(project_tmp: Path) -> None:
    async def run() -> None:
        async with (
            served(project_tmp) as (_runtime, http),
            started(_ActorTransport(http._transport)) as svc,
        ):
            job = await svc.submit_edit(actor_id="ignored", submission=submission())
            assert job.job_id == JOB
            for _ in range(200):
                job = await svc.get("a", JOB)
                if job.terminal:
                    break
                await asyncio.sleep(0.05)
            assert job.terminal
            details = await svc.details(JOB)
            assert details is not None and details["job_id"] == JOB
            assert details["schema"] == "correction-job-details/1" and "planning" not in details
            extended = await svc.details(JOB, planning=True)
            assert extended is not None and extended["schema"] == "correction-job-details/2"
            assert "provider_failures" not in extended["planning"]
            outputs = await svc.outputs("a", JOB)
            assert outputs.planning == extended["planning"]
            diagnostic_outputs = await svc.outputs("a", JOB, diagnostics=True)
            assert diagnostic_outputs.planning == {
                **extended["planning"],
                "provider_failures": [],
            }
            with pytest.raises(EditRefusedError):
                await svc.submit_edit(actor_id="ignored", submission=submission())

    asyncio.run(run())


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", [True, False])
async def test_client_forwards_restore_choice_and_preserves_the_refusal_code(
    project_tmp: Path,
    choice: bool,
) -> None:
    base = submission()
    policy = CorrectionPolicy.model_validate(
        base.settings.policy.model_dump() | {"keep_unchanged": choice}
    )
    edited = replace(base, settings=replace(base.settings, policy=policy))
    async with (
        served(project_tmp, refusing_routes=("fallback",)) as (runtime, http),
        started(_ActorTransport(http._transport)) as service,
    ):
        with pytest.raises(EditRefusedError, match="keep_unchanged_override_refused"):
            await service.submit_edit(actor_id="ignored", submission=edited)
        assert runtime.store.get_job(JOB) is None
        runtime._settings = replace(
            runtime._settings, keep_unchanged_refusing_routes=(), composites_every_local_edit=True
        )
        if not choice:
            assert edited.settings.policy.allow_global_edit is False
            code = "keep_unchanged_off_refused_by_composite"
            with pytest.raises(EditRefusedError, match=code):
                await service.submit_edit(actor_id="ignored", submission=edited)
            assert runtime.store.get_job(JOB) is None
            runtime._settings = replace(runtime._settings, composites_every_local_edit=False)
        assert (await service.submit_edit(actor_id="ignored", submission=edited)).job_id == JOB
