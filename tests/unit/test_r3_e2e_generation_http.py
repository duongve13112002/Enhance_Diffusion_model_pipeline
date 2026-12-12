"""CPU tests for the driver's HTTP mode (``--service-client``) against the real generation routes.

The model backends are labelled doubles (scripted stages, a scripted corrector that serves a
fixed corrected image); the driver, the HTTP adapter, the routes and the pipeline service are the
real code. A pass proves mode selection, profile binding, evidence and lifecycle, not live
inference or image quality.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from image_correction.generation_http_client import HttpGenerationService
from image_correction.generation_jobs_api import mount_generation_routes
from image_correction.generation_pipeline import GenerationPipelineError
from image_correction.generation_references import (
    GenerationAllocationRecord,
    reference_trim_record,
)
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE
from tests.unit.test_generation_correction_stage import corrected, failing_stages
from tests.unit.test_generation_http_client import (
    ACTOR,
    CORRECTED,
    CORRECTED_SHA,
    ROOT,
    CorrectedStub,
)
from tests.unit.test_generation_jobs_api import limits
from tests.unit.test_r3_e2e_generation_driver import (
    FakeClock,
    _completed_service,
    _plan_dict,
    _read,
    _run_live,
    _wire,
    drv,
)

RUNTIME_SHA = "d" * 64
CLIENT_CONFIG = Path("configs/client.yaml")
CLIENT_YAML = (ROOT / "configs/evaluation/r3-gen-8gb-correction-client.example.yaml").read_text(
    encoding="utf-8"
)
RUN_DIR = "runs/e2e-test/live-1"


def _identity(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "contract": "generation-jobs/2",
        "service_id": "correction",
        "config_sha256": RUNTIME_SHA,
        "correction_mode": "after_generation",
        "correction_provider_profile_id": "profile-1",
        "unsupported_fields": [],
    }
    values.update(updates)
    return values


def _pipeline(mode: str = "after_generation") -> Any:
    return SimpleNamespace(
        enabled=True,
        acceptance=SimpleNamespace(selection="automatic"),
        # The VLM arm table reads the route-A selection (A3); none is configured here.
        retrieval=SimpleNamespace(concept_selection=None),
        correction=SimpleNamespace(mode=mode, provider_profile_id="profile-1"),
    )


def _app(service: Any, identity: dict[str, Any]) -> FastAPI:
    """The real routes in the loopback development-actor mode of the example listener."""

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    mount_generation_routes(
        app,
        service=service,
        limits=limits(),
        authorize_request=lambda _request: ACTOR,
        identity=identity,
    )
    return app


class Wiring:
    """Routes the driver's HTTP client to an in-memory transport and records every client."""

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self.transport = transport
        self.clients: list[HttpGenerationService] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        wiring = self

        class Factory:
            @staticmethod
            def from_resolved(settings: Any, _resolved: Any) -> HttpGenerationService:
                async def no_sleep(_seconds: float) -> None:
                    return None

                client = HttpGenerationService(
                    settings,
                    authorization=None,
                    ca_bundle=None,
                    transport=wiring.transport,
                    sleep=no_sleep,
                )
                wiring.clients.append(client)
                return client

        monkeypatch.setattr(drv, "HttpGenerationService", Factory)

    def all_closed(self) -> bool:
        return bool(self.clients) and all(client._client is None for client in self.clients)


async def _fast_sleep(_seconds: float) -> None:
    await asyncio.sleep(0.01)


def _prepare(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: Any = None) -> Any:
    runtime = _wire(
        monkeypatch,
        tmp_path,
        service=AssertionError("HTTP mode must not build an in-process service"),
        pipeline=profile or _pipeline(),
    )
    (tmp_path / CLIENT_CONFIG).write_bytes(CLIENT_YAML.encode())
    plan = _plan_dict(
        cases=[
            {
                "case_id": "e2e-a",
                "prompt": PROMPT_TAGS,
                "n": 2,
                "generator_id": None,
                "seed": None,
                "allow_cloud": False,
                "aspect_ratio": None,
                "size": None,
            }
        ],
        poll_interval_seconds=0.05,
        job_deadline_seconds=30,
        run_deadline_seconds=60,
    )
    (tmp_path / "configs" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.setattr(
        drv.run_plan, "__kwdefaults__", {**drv.run_plan.__kwdefaults__, "sleep": _fast_sleep}
    )
    return runtime


def _setup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    server_pipeline: Any = None,
    profile: Any = None,
    identity: dict[str, Any] | None = None,
    corrector: Any = "default",
) -> tuple[Any, Wiring, Any]:
    # S0.6: a passing generation wins its tie with a passing correction (decision 384(3)), so
    # the served image is the correction only when the generation did not pass.
    settings = server_pipeline or corrected()
    service, _stages, _store = make_service(
        tmp_path / "server",
        failing_stages(settings) if server_pipeline is None else None,
        settings=settings,
        corrector=CorrectedStub() if corrector == "default" else corrector,
    )
    app = _app(service, identity or _identity())
    wiring = Wiring(httpx.ASGITransport(app=app))
    wiring.install(monkeypatch)
    return service, wiring, _prepare(monkeypatch, tmp_path, profile)


def _http_run(tmp_path: Path) -> tuple[int, dict[str, Any]]:
    return _run_live(tmp_path, service_client=CLIENT_CONFIG)


def test_correction_on_without_a_service_client_is_refused_not_turned_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _prepare(monkeypatch, tmp_path)
    with pytest.raises(drv.E2EError) as caught:
        _run_live(tmp_path)
    assert caught.value.code == "correction_requires_http_mode"
    assert not runtime.closed
    assert not (tmp_path / RUN_DIR).exists()


def test_http_mode_runs_through_the_real_routes_and_binds_the_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, runtime = _setup(monkeypatch, tmp_path)
    code, summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert code == 0 and summary["cases_completed"] == 1
    assert wiring.all_closed() and len(wiring.clients) == 1
    assert not runtime.closed  # no model runtime was opened in this process
    run = tmp_path / RUN_DIR
    environment = _read(run / "environment.json")
    mode = environment["generation_service"]
    assert mode["mode"] == "http" and mode["base_url"] == "http://127.0.0.1:8070"
    # Decision 305: HTTP mode names the methods of the profile the server's digest matched.
    assert environment["methods"]["relative_count"] == "double-method"
    assert mode["authenticated"] is False and mode["profile_digest_match"] is True
    assert mode["server_runtime_config_sha256"] == RUNTIME_SHA
    assert mode["local_runtime_config_sha256"] == RUNTIME_SHA
    assert mode["service_id"] == "correction" and mode["contract"] == "generation-jobs/2"
    assert mode["correction_mode"] == "after_generation"
    assert mode["correction_provider_profile_id"] == "profile-1"
    assert mode["client_config"] == CLIENT_CONFIG.as_posix()
    assert mode["client_config_sha256"] == hashlib.sha256(CLIENT_YAML.encode()).hexdigest()
    case = run / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert terminal["status"] == "completed" and terminal["deliverable_kind"] == "correction"
    assert terminal["deliverable_sha256"] == CORRECTED_SHA
    assert terminal["raw_candidate_sha256"] not in (None, CORRECTED_SHA)
    assert terminal["correction"] is not None and terminal["deliverable"]["kind"] == "correction"
    assert (case / "deliverable.png").read_bytes() == CORRECTED
    selected = terminal["result"]["selected_candidate"]
    raw = case / "candidates" / f"candidate-{selected}.png"
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == terminal["raw_candidate_sha256"]
    assert raw.read_bytes() != CORRECTED
    job = _read(case / "job.json")
    assert job["actor_id"] is None and job["job_id"] == terminal["job_id"]
    assert _read(case / "timing.json") is not None


def test_a_server_running_another_profile_is_refused_before_any_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(
        monkeypatch, tmp_path, identity=_identity(config_sha256="e" * 64)
    )
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert caught.value.code == "server_profile_mismatch"
    assert wiring.all_closed()
    assert not (tmp_path / RUN_DIR).exists()


@pytest.mark.parametrize(
    "updates",
    [
        {"correction_mode": "off"},
        {"correction_mode": None},
        {"correction_provider_profile_id": "other-profile"},
        {"correction_provider_profile_id": None},
    ],
)
def test_a_server_with_another_correction_route_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, updates: dict[str, Any]
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path, identity=_identity(**updates))
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert caught.value.code == "server_correction_mismatch"
    assert wiring.all_closed()


def test_a_service_that_is_not_the_expected_one_is_refused_and_the_client_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(
        monkeypatch, tmp_path, identity=_identity(service_id="someone-else")
    )
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert caught.value.code == "service_identity_mismatch"
    assert wiring.all_closed()


@pytest.mark.parametrize(
    "text",
    [
        "contract: generation-jobs/2\n",
        CLIENT_YAML.replace("generation-jobs/2", "generation-jobs/1"),
        "not: [valid\n",
        "- a list\n",
        CLIENT_YAML.replace("max_endpoint_attempts: 3", "max_endpoint_attempts: 0"),
        CLIENT_YAML + "max_attempts: 3\n",
        CLIENT_YAML.replace(
            "- url: http://127.0.0.1:8070",
            "- url: http://127.0.0.1:8070\n- url: http://127.0.0.1:8071",
        ),
        CLIENT_YAML.replace("http://127.0.0.1:8070", "http://10.0.0.5:8070"),
    ],
)
def test_an_invalid_client_configuration_fails_before_any_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    (tmp_path / CLIENT_CONFIG).write_text(text, encoding="utf-8")
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert caught.value.code == "service_client_config_invalid"
    assert wiring.clients == []
    assert not (tmp_path / RUN_DIR).exists()


def test_a_missing_client_configuration_is_a_fixed_setup_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    (tmp_path / CLIENT_CONFIG).unlink()
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert caught.value.code == "service_client_config_invalid"
    assert wiring.clients == []


def test_an_unreachable_service_fails_with_the_client_code_and_no_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("test-owned: connection refused")

    wiring = Wiring(httpx.MockTransport(refuse))
    wiring.install(monkeypatch)
    _prepare(monkeypatch, tmp_path)
    with pytest.raises(drv.E2EError) as caught:
        _http_run(tmp_path)
    assert caught.value.code == "generation_transport_failed"
    assert wiring.all_closed()
    assert not (tmp_path / RUN_DIR).exists()


def test_correction_off_over_http_delivers_the_selected_candidate_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert code == 0
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert terminal["deliverable_kind"] == "generation" and terminal["correction"] is None
    assert terminal["deliverable_sha256"] == terminal["raw_candidate_sha256"] is not None
    assert (case / "deliverable.png").exists()
    mode = _read(tmp_path / RUN_DIR / "environment.json")["generation_service"]
    assert mode["correction_mode"] == "off"
    assert wiring.all_closed()


def test_in_process_mode_records_its_mode_and_never_opens_a_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, service=_completed_service("prompt a", "prompt b"))
    monkeypatch.setattr(
        drv.run_plan, "__kwdefaults__", {**drv.run_plan.__kwdefaults__, "sleep": FakeClock().sleep}
    )
    opened: list[object] = []
    monkeypatch.setattr(drv, "HttpGenerationService", lambda *a, **k: opened.append(a))
    code, _summary = _run_live(tmp_path)
    assert code == 0 and opened == []
    environment = _read(tmp_path / RUN_DIR / "environment.json")
    assert environment["generation_service"] == {"mode": "in_process"}


def test_a_deliverable_that_is_not_the_recorded_digest_makes_the_case_incomplete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    corrector = CorrectedStub(b"\x89PNG\r\n\x1a\nother", claimed=CORRECTED_SHA)
    service, wiring, _runtime = _setup(monkeypatch, tmp_path, corrector=corrector)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == "deliverable_digest_mismatch"
    assert not (case / "deliverable.png").exists()
    assert code != 0
    assert wiring.all_closed()


class TamperingTransport(httpx.AsyncBaseTransport):
    """A server that lies: it answers one route with bytes the job record does not name."""

    def __init__(self, inner: httpx.AsyncBaseTransport, route: str) -> None:
        self.inner = inner
        self.route = route

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        reply = await self.inner.handle_async_request(request)
        if request.url.path.endswith(self.route) or self.route in request.url.path:
            await reply.aread()
            # R3-ALWAYS-IMAGE (S0.6): the lie keeps the real X-Image-* label headers, so the
            # digest binding (not a missing label) is what refuses the tampered bytes.
            headers = {"content-type": "image/png", "cache-control": "no-store"}
            headers.update({k: v for k, v in reply.headers.items() if k.startswith("x-image-")})
            return httpx.Response(
                200, headers=headers, content=b"\x89PNG\r\n\x1a\ntampered-by-the-test"
            )
        return reply


@pytest.mark.parametrize(
    ("route", "error_key", "expected"),
    [
        ("/deliverable", "deliverable_error", "deliverable_digest_mismatch"),
        ("/candidates/", "error", "candidate_digest_mismatch"),
    ],
)
def test_bytes_the_record_does_not_name_are_never_written_as_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, route: str, error_key: str, expected: str
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    wiring.transport = TamperingTransport(wiring.transport, route)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert terminal["status"] == "evidence_incomplete" and code != 0
    assert terminal[error_key] == expected
    assert not (case / "deliverable.png").exists()
    if route == "/candidates/":
        assert not list((case / "candidates").glob("*"))
    assert wiring.all_closed()


def test_a_service_error_while_waiting_ends_the_run_with_a_service_error_row(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)

    async def broken(self: HttpGenerationService, actor_id: str, job_id: str) -> Any:
        raise GenerationPipelineError("generation_http_503", 503)

    monkeypatch.setattr(HttpGenerationService, "get", broken)
    code, summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    assert code != 0 and summary["abort_code"] == "service_error"
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    assert terminal["status"] == "service_error"
    assert terminal["reason_code"] == "generation_http_503"
    assert wiring.all_closed()


def test_the_cli_flag_reaches_run_live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    async def fake(**arguments: Any) -> tuple[int, dict[str, Any]]:
        seen.update(arguments)
        return 0, {"status": "ok"}

    monkeypatch.setattr(drv, "run_live", fake)
    monkeypatch.setattr(drv, "_preflight_refusal", lambda *_args: None)  # gate: its own tests
    base = [
        "--project-root",
        str(tmp_path),
        "--config",
        "c",
        "--gpu-probe-timeout-seconds",
        "15",
        "--plan",
        "p",
        "--confirm-live",
        "--preflight-profile",
        DOUBLE_PROFILE,
        "--verdict-gate",
        "configs/evaluation/r3-verdict-gate.example.yaml",
    ]
    assert drv.main([*base, "--service-client", "configs/client.yaml"]) == 0
    assert seen["service_client"] == Path("configs/client.yaml")
    seen.clear()
    assert drv.main(base) == 0
    assert seen["service_client"] is None


# --- attempt 2: a step whose outcome cannot be proven stops the run -----------------------------
#
# Fail-closed invariant: in HTTP mode the next case starts only after a case ended with a proven
# outcome (a terminal job whose paid-call record was read, or a refusal the service proved with
# a 4xx and its own error code). An unknown submit outcome, an omitted record or an unanswered
# poll sets `abort_code` and every later case is `skipped_after_abort`.


def _two_cases(tmp_path: Path) -> None:
    path = tmp_path / "configs" / "plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    second = {**plan["cases"][0], "case_id": "e2e-b"}
    plan["cases"] = [plan["cases"][0], second]
    path.write_text(json.dumps(plan), encoding="utf-8")


def _json_reply(status: int, body: Any) -> httpx.Response:
    return httpx.Response(
        status, json=body, headers={"content-type": "application/json", "cache-control": "no-store"}
    )


class SubmitTransport(httpx.AsyncBaseTransport):
    """A network that misbehaves on the first submit only (the first case)."""

    def __init__(self, inner: httpx.AsyncBaseTransport, behaviour: str) -> None:
        self.inner = inner
        self.behaviour = behaviour
        self.submits = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        is_submit = request.method == "POST" and request.url.path == "/v1/generation/jobs"
        if not is_submit:
            return await self.inner.handle_async_request(request)
        self.submits += 1
        if self.submits > 1 and self.behaviour == "refuse_once":
            return await self.inner.handle_async_request(request)
        if self.behaviour == "reply_lost":
            await self.inner.handle_async_request(request)  # the server admitted the job
            raise httpx.ReadTimeout("the reply never arrived")
        if self.behaviour == "timeout":
            raise httpx.ReadTimeout("no answer")
        if self.behaviour == "transport":
            raise httpx.ConnectError("reset")
        if self.behaviour == "http_503":
            return _json_reply(503, {"error": "busy"})
        if self.behaviour == "http_500":
            return _json_reply(500, {"error": "boom"})
        if self.behaviour == "refused_unparsed":
            return _json_reply(400, {"detail": "no error key"})
        if self.behaviour == "malformed_receipt":
            return _json_reply(202, {"job_id": "gen-" + "a" * 24})
        return _json_reply(409, {"error": "queue_full"})  # refuse / refuse_once


@pytest.mark.parametrize(
    ("behaviour", "reason"),
    [
        ("reply_lost", "generation_timeout"),
        ("timeout", "generation_timeout"),
        ("transport", "generation_transport_failed"),
        ("http_503", "generation_http_503"),
        ("http_500", "boom"),
        ("refused_unparsed", "generation_http_400"),
        ("malformed_receipt", "generation_reply_malformed"),
    ],
)
def test_a_submit_with_an_unknown_outcome_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, behaviour: str, reason: str
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    _two_cases(tmp_path)
    transport = SubmitTransport(wiring.transport, behaviour)
    wiring.transport = transport
    code, summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    run = tmp_path / RUN_DIR
    first = _read(run / "e2e-a" / "terminal.json")
    assert code != 0 and summary["abort_code"] == "service_error"
    assert first["status"] == "service_error" and first["reason_code"] == reason
    assert first["idempotency_key"] == "live-1-e2e-a"  # the PM can look the job up by this key
    assert _read(run / "e2e-b" / "terminal.json")["status"] == "skipped_after_abort"
    assert transport.submits <= 3  # the client's own bounded retries; no second case submitted
    assert wiring.all_closed()


def test_only_a_proven_refusal_lets_the_next_case_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    _two_cases(tmp_path)
    wiring.transport = SubmitTransport(wiring.transport, "refuse_once")
    code, summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    run = tmp_path / RUN_DIR
    first = _read(run / "e2e-a" / "terminal.json")
    assert (first["status"], first["reason_code"]) == ("submit_refused", "queue_full")
    assert _read(run / "e2e-b" / "terminal.json")["status"] == "completed"
    assert summary["abort_code"] is None and code == 1  # a finished run with one refused case
    assert wiring.all_closed()


class RecordRewriter(httpx.AsyncBaseTransport):
    """A server whose job record differs from the real one: ``edit`` rewrites each job reply."""

    def __init__(self, inner: httpx.AsyncBaseTransport, edit: Any) -> None:
        self.inner = inner
        self.edit = edit

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        reply = await self.inner.handle_async_request(request)
        path = request.url.path
        if request.method != "GET" or "/candidates/" in path or path.endswith("/deliverable"):
            return reply
        if not path.startswith("/v1/generation/jobs/gen-"):
            return reply
        await reply.aread()
        body = json.loads(reply.content)
        self.edit(body)
        return _json_reply(reply.status_code, body)


def _omit_record(body: dict[str, Any]) -> None:
    body["record"] = {"record_omitted": "response_limit"}


def test_an_omitted_record_makes_the_paid_call_count_unknowable_and_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    _two_cases(tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, _omit_record)
    code, summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    run = tmp_path / RUN_DIR
    first = _read(run / "e2e-a" / "terminal.json")
    calls = _read(run / "e2e-a" / "calls.json")
    assert code != 0 and summary["abort_code"] == "cloud_call_record_unreadable"
    assert first["status"] == "evidence_incomplete" and first["error"] == "record_omitted"
    assert calls["gemini"]["call_record"] == "cloud_call_record_unreadable"
    assert _read(run / "e2e-b" / "terminal.json")["status"] == "skipped_after_abort"
    assert wiring.all_closed()


def _edit_deliverable(**changes: Any) -> Any:
    def edit(body: dict[str, Any]) -> None:
        declared = body["record"].get("deliverable")
        if declared is not None:
            declared.update(changes)

    return edit


def _same_as_raw(body: dict[str, Any]) -> None:
    record = body["record"]
    declared = record.get("deliverable")
    if declared is not None:
        raw = record["generation"]["candidates"][declared["candidate_index"]]["sha256"]
        declared["sha256"] = raw


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        (_edit_deliverable(sha256=None), "deliverable_digest_missing"),
        (_edit_deliverable(sha256=7), "deliverable_digest_missing"),
        (_edit_deliverable(candidate_index=7), "deliverable_selection_mismatch"),
        (_edit_deliverable(candidate_index=None), "deliverable_selection_mismatch"),
        (_edit_deliverable(source_sha256="0" * 64), "deliverable_source_mismatch"),
        (_edit_deliverable(kind="weird"), "deliverable_kind_unknown"),
        (_same_as_raw, "deliverable_not_corrected"),
    ],
)
def test_a_deliverable_that_is_not_the_selected_candidates_correction_is_never_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, edit: Any, expected: str
) -> None:
    service, wiring, _runtime = _setup(monkeypatch, tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, edit)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == expected
    assert not list(case.glob("deliverable.*"))
    assert wiring.all_closed()


def test_a_generation_deliverable_must_be_the_selected_candidate_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )

    def declare_generation(body: dict[str, Any]) -> None:
        result = body["record"].get("result")
        selected = result.get("selected_candidate") if isinstance(result, dict) else None
        if type(selected) is int:
            body["record"]["deliverable"] = {
                "kind": "generation",
                "candidate_index": selected,
                "sha256": "0" * 64,
            }

    wiring.transport = RecordRewriter(wiring.transport, declare_generation)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == "deliverable_source_mismatch"
    assert not list(case.glob("deliverable.*"))


def test_a_selected_candidate_that_was_never_verified_is_incomplete_not_a_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )

    def hide_candidates(body: dict[str, Any]) -> None:
        generation = body["record"].get("generation")
        if generation is not None:
            generation["produced"] = 0

    wiring.transport = RecordRewriter(wiring.transport, hide_candidates)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    # R3-ALWAYS-IMAGE (S0.6, was selected_candidate_unverified): the record now always declares
    # a deliverable, so the hidden candidate is refused by the selection binding; the run is
    # still incomplete and writes no deliverable (the script's old workaround is B6).
    assert terminal["deliverable_error"] == "deliverable_selection_mismatch"
    assert not list(case.glob("deliverable.*"))


def test_a_record_with_no_deliverable_and_a_hidden_selected_candidate_is_incomplete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """B1 fix round 1 (F4), re-pointed by B6: the script's ``selected_candidate_unverified``
    branch is gone. A record whose result selects a candidate but that declares no deliverable
    breaks the always-image contract: ``no_deliverable``, nothing is written as a deliverable
    (the hidden candidate is never filled in)."""

    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )

    def hide_candidates_and_deliverable(body: dict[str, Any]) -> None:
        body["record"].pop("deliverable", None)
        generation = body["record"].get("generation")
        if generation is not None:
            generation["produced"] = 0

    wiring.transport = RecordRewriter(wiring.transport, hide_candidates_and_deliverable)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == "no_deliverable"
    assert not list(case.glob("deliverable.*"))


def test_a_record_with_no_deliverable_never_delivers_even_a_verified_selected_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The sibling branch, re-pointed by B6 (was: the verified selected candidate is the
    deliverable): the candidate is downloaded and bound to the record's digest and kept as a
    candidate file, but a record that declares no deliverable is ``no_deliverable`` and the
    case is ``evidence_incomplete``; the driver does not decide what the image is."""

    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )

    def drop_deliverable(body: dict[str, Any]) -> None:
        body["record"].pop("deliverable", None)

    wiring.transport = RecordRewriter(wiring.transport, drop_deliverable)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == "no_deliverable"
    assert not list(case.glob("deliverable.*"))
    assert terminal["deliverable_sha256"] is None and terminal["deliverable_label"] is None
    assert len(terminal["candidate_files"]) == 2  # both produced candidates are still kept


def _uncorrected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Any, Wiring]:
    service, wiring, _runtime = _setup(
        monkeypatch,
        tmp_path,
        server_pipeline=pipeline_settings(),
        profile=_pipeline("off"),
        identity=_identity(correction_mode="off"),
        corrector=None,
    )
    return service, wiring


def _failed_with_candidate(**changes: Any) -> Any:
    """A record shaped like a FAILED job that kept a candidate: no ``result``, a generation
    deliverable bound to the digest the record states for that candidate."""

    def edit(body: dict[str, Any]) -> None:
        record = body["record"]
        declared = record.get("deliverable")
        if declared is None:  # a job still in flight declares nothing yet
            return
        stated = record["generation"]["candidates"][declared["candidate_index"]]["sha256"]
        record.pop("result", None)
        declared.update({"kind": "generation", "state": "failed", "sha256": stated, **changes})

    return edit


def test_a_job_without_a_result_is_read_from_the_deliverable_route_and_bound_to_its_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """B2 F8: no candidate route serves a job without a result (409 ``job_has_no_result``), so
    the driver reads ``/deliverable`` on its own, bound to the digest the record states."""

    service, wiring = _uncorrected(monkeypatch, tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, _failed_with_candidate())
    _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert terminal["deliverable_error"] is None and terminal["error"] is None
    assert terminal["candidate_files"] == []  # the candidate route was never called
    assert terminal["deliverable_kind"] == "generation"
    assert terminal["deliverable_sha256"] == terminal["raw_candidate_sha256"] is not None
    assert len(list(case.glob("deliverable.*"))) == 1


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"sha256": "0" * 64}, "deliverable_source_mismatch"),
        ({"state": "completed"}, "deliverable_selection_mismatch"),
        ({"state": None}, "deliverable_selection_mismatch"),
        ({"kind": "correction"}, "deliverable_selection_mismatch"),
        ({"candidate_index": 5}, "deliverable_selection_mismatch"),
        ({"candidate_index": None}, "deliverable_selection_mismatch"),
    ],
)
def test_a_deliverable_without_a_result_is_refused_unless_it_is_a_failed_generation_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, changes: dict[str, Any], expected: str
) -> None:
    service, wiring = _uncorrected(monkeypatch, tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, _failed_with_candidate(**changes))
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    case = tmp_path / RUN_DIR / "e2e-a"
    terminal = _read(case / "terminal.json")
    assert code != 0 and terminal["status"] == "evidence_incomplete"
    assert terminal["deliverable_error"] == expected
    assert not list(case.glob("deliverable.*"))


def test_the_case_row_states_the_deliverables_label_reasons_and_unmet_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, _wiring = _uncorrected(monkeypatch, tmp_path)
    _http_run(tmp_path)
    asyncio.run(service.aclose())
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    declared = terminal["deliverable"]
    assert terminal["deliverable_label"] == declared["label"] is not None
    assert terminal["deliverable_reason_codes"] == declared["reason_codes"]
    assert terminal["deliverable_unmet_requirement_ids"] == declared["unmet_requirement_ids"]


def _with_trim(edit: Any = None, *, keep: bool = True) -> Any:
    """Give the record a stored bundle digest and a trim record, optionally edited or removed."""

    def change(body: dict[str, Any]) -> None:
        retrieval = body["record"].setdefault("retrieval", {})
        retrieval["bundle_sha256"] = "ab" * 32
        retrieval.pop("reference_trim", None)
        if keep:
            trim = reference_trim_record(
                bundle_sha256="ab" * 32, limit=1, sent=["asset-1"], allocations=()
            )
            if edit is not None:
                edit(trim)
            retrieval["reference_trim"] = trim

    return change


@pytest.mark.parametrize(
    ("rewrite", "error"),
    [
        (_with_trim(), None),
        (_with_trim(keep=False), "reference_trim_missing"),
        (_with_trim(lambda t: t["sent"].append("forged")), "reference_trim_digest_mismatch"),
        (_with_trim(lambda t: t.update(bundle_sha256="cd" * 32)), "reference_trim_bundle_mismatch"),
        (_with_trim(lambda t: t.pop("limit")), "reference_trim_malformed"),
    ],
    ids=["valid", "missing", "tampered", "foreign_bundle", "malformed"],
)
def test_the_case_row_carries_the_trim_record_and_refuses_one_that_does_not_verify(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rewrite: Any, error: str | None
) -> None:
    service, wiring = _uncorrected(monkeypatch, tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, rewrite)
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    assert terminal["reference_trim_error"] == error
    if error is None:
        assert terminal["reference_trim"]["sent"] == ["asset-1"]
        assert terminal["status"] == "completed" and code == 0
    else:
        assert terminal["status"] == "evidence_incomplete" and code != 0


def _with_drops(stored: Any = None) -> Any:
    """A record whose trim dropped one extra by the keyword limit and one off-concept reference."""

    def change(body: dict[str, Any]) -> None:
        allocations = tuple(
            GenerationAllocationRecord(
                keyword_id="G1",
                requirement_id="req-1",
                record_id=f"rec-{index}",
                reference_asset_id=f"asset-{index}",
                blob_id=f"{index:064x}",
                rank=index,
                fusion=0.5,
                raw_cosine=0.5,
                outcome=outcome,
            )
            for index, outcome in enumerate(
                ("sent", "dropped_by_keyword_limit", "dropped_reference_off_concept"), start=1
            )
        )
        retrieval = body["record"].setdefault("retrieval", {})
        retrieval["bundle_sha256"] = "ab" * 32
        retrieval["reference_trim"] = reference_trim_record(
            bundle_sha256="ab" * 32, limit=1, sent=["asset-1"], allocations=allocations
        )
        if stored is not None:
            retrieval["reference_drop_codes"] = stored

    return change


def test_the_case_row_names_a_code_for_each_dropped_outcome(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring = _uncorrected(monkeypatch, tmp_path)
    wiring.transport = RecordRewriter(wiring.transport, _with_drops())
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    assert terminal["reference_drop_codes"] == [
        "reference_dropped_by_keyword_limit",
        "reference_dropped_reference_off_concept",
    ]
    # Visibility only: the verdict path is the one of a run without a drop.
    assert terminal["reference_trim_error"] is None and terminal["status"] == "completed"
    assert code == 0


def test_a_stored_drop_code_list_that_is_not_the_trims_is_no_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, wiring = _uncorrected(monkeypatch, tmp_path)
    forged = ["reference_dropped_by_cap"]
    wiring.transport = RecordRewriter(wiring.transport, _with_drops(forged))
    code, _summary = _http_run(tmp_path)
    asyncio.run(service.aclose())
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    assert terminal["reference_trim_error"] == "reference_drop_codes_mismatch"
    assert terminal["status"] == "evidence_incomplete" and code != 0


def test_a_run_without_retrieval_has_no_trim_and_no_trim_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, _wiring = _uncorrected(monkeypatch, tmp_path)
    _http_run(tmp_path)
    asyncio.run(service.aclose())
    terminal = _read(tmp_path / RUN_DIR / "e2e-a" / "terminal.json")
    assert terminal["reference_trim"] is None and terminal["reference_trim_error"] is None
    assert terminal["reference_drop_codes"] == []
