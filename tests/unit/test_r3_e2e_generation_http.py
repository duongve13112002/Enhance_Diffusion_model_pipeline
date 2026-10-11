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
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_generation_correction_stage import corrected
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
        "contract": "generation-jobs/1",
        "service_id": "correction",
        "config_sha256": RUNTIME_SHA,
        "correction_mode": "after_generation",
        "correction_provider_profile_id": "profile-1",
    }
    values.update(updates)
    return values


def _pipeline(mode: str = "after_generation") -> Any:
    return SimpleNamespace(
        enabled=True,
        acceptance=SimpleNamespace(selection="automatic"),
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
    service, _stages, _store = make_service(
        tmp_path / "server",
        settings=server_pipeline or corrected(correct_when="always"),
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
    mode = _read(run / "environment.json")["generation_service"]
    assert mode["mode"] == "http" and mode["base_url"] == "http://127.0.0.1:8070"
    assert mode["authenticated"] is False and mode["profile_digest_match"] is True
    assert mode["server_runtime_config_sha256"] == RUNTIME_SHA
    assert mode["local_runtime_config_sha256"] == RUNTIME_SHA
    assert mode["service_id"] == "correction" and mode["contract"] == "generation-jobs/1"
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
        "contract: generation-jobs/1\n",
        "not: [valid\n",
        "- a list\n",
        CLIENT_YAML.replace("max_attempts: 3", "max_attempts: 9"),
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
            return httpx.Response(
                200,
                headers={"content-type": "image/png", "cache-control": "no-store"},
                content=b"\x89PNG\r\n\x1a\ntampered-by-the-test",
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
    base = ["--project-root", str(tmp_path), "--config", "c", "--plan", "p", "--confirm-live"]
    assert drv.main([*base, "--service-client", "configs/client.yaml"]) == 0
    assert seen["service_client"] == Path("configs/client.yaml")
    seen.clear()
    assert drv.main(base) == 0
    assert seen["service_client"] is None
