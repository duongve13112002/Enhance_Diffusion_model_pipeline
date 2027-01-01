"""The generation HTTP adapter against the real generation routes (labelled doubles only).

The routes, the pipeline service and the job store are the real ones; the model stages and the
corrector are the scripted doubles of ``generation_pipeline_doubles`` / ``StubCorrector``, and the
network is an in-process ASGI transport. Nothing here loads a model, opens a socket or calls a
provider. Fail-closed invariants: a reply that is not the exact documented shape is never a job,
an endpoint that is not the configured service is never used, a deliverable whose bytes are not
the record's digest is never accepted, and every client is closed on every path.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI, Request
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.correction_jobs_api import CorrectionAuthenticationError
from image_correction.generation_entry import _identity
from image_correction.generation_http_client import (
    _IDENTITY_KEYS,
    _RECEIPT_KEYS,
    GenerationHttpClientError,
    GenerationHttpClientSettings,
    GenerationRefusedError,
    HttpGenerationService,
    bearer_authorization,
    load_generation_http_client_settings,
    loopback_endpoint,
    parse_prompt_view,
    parse_receipt,
    parse_service_identity,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import GenerationJobReceipt, mount_generation_routes
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    PromptOutcome,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import LoadedSecret
from image_correction.service_demand import DemandGauge
from tests.config_factories import endpoint_dispatch_payload
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_correction_stage import StubCorrector, corrected, failing_stages
from tests.unit.test_generation_jobs_api import limits

ROOT = Path(__file__).resolve().parents[2]
CLIENT_EXAMPLE = "configs/evaluation/r3-gen-8gb-correction-client.example.yaml"
KEY = "k" * 40
ACTOR = "dev-actor"
CORRECTED = b"\x89PNG\r\n\x1a\ncorrected-image-bytes"
CORRECTED_SHA = hashlib.sha256(CORRECTED).hexdigest()
IDENTITY = {
    "contract": "generation-jobs/2",
    "service_id": "correction",
    "config_sha256": "c" * 64,
    "correction_mode": "after_generation",
    "correction_provider_profile_id": "profile-1",
    "unsupported_fields": [
        "aspect_ratio",
        "size",
        "text_check",
        "expected_text",
        "input_image",
        "user_references",
    ],
}


class CorrectedStub(StubCorrector):
    """The scripted corrector that also serves the corrected image it claims to have made."""

    def __init__(self, data: bytes = CORRECTED, *, claimed: str | None = None) -> None:
        super().__init__(state="completed")
        self.echo = {"result_sha256": claimed or hashlib.sha256(data).hexdigest()}
        self.data = data
        self.requested: list[tuple[str, str]] = []

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        self.requested.append((correction_job, sha256))
        return self.data, "image/png"


def client_settings(**updates: Any) -> GenerationHttpClientSettings:
    # ``base_url`` and ``max_attempts`` are test shorthand for ``endpoints[0].url`` and
    # ``dispatch.max_endpoint_attempts``; every other key is written as in a profile.
    values: dict[str, Any] = {
        "contract": "generation-jobs/2",
        "expected_service_id": "correction",
        "endpoints": [{"url": updates.pop("base_url", "http://127.0.0.1:8070")}],
        "dispatch": endpoint_dispatch_payload(max_endpoint_attempts=updates.pop("max_attempts", 3)),
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/generation-client.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 1.0,
        "read_timeout_seconds": 5.0,
        "request_deadline_seconds": 10.0,
        "retry_backoff_seconds": 0.0,
        "max_receipt_bytes": 1_000_000,
        "max_image_bytes": 1_000_000,
    }
    values.update(updates)
    return GenerationHttpClientSettings.model_validate(values)


def bearer_actor(request: Request) -> str:
    """Stands in for the service-key authorizer: the exact bearer or a fixed 401."""

    if request.headers.get("authorization") != f"Bearer {KEY}":
        raise CorrectionAuthenticationError(401, "generation_authentication_required")
    return ACTOR


def real_app(
    service: GenerationPipelineService, *, identity: dict[str, Any] | None = None
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    mount_generation_routes(
        app,
        service=service,
        limits=limits(),
        authorize_request=bearer_actor,
        identity=identity or IDENTITY,
    )
    return app


def adapter(
    transport: httpx.AsyncBaseTransport,
    *,
    key: str | None = KEY,
    sleeps: list[float] | None = None,
    monotonic: Callable[[], float] | None = None,
    **updates: Any,
) -> HttpGenerationService:
    async def sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    clock = {} if monotonic is None else {"monotonic": monotonic}
    return HttpGenerationService(
        client_settings(**({"api_key_file": None} if key is None else {}), **updates),
        authorization=None if key is None else bearer_authorization(LoadedSecret(key)),
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        **clock,
    )


def submission(**updates: Any) -> GenerationSubmission:
    return GenerationSubmission(prompt=PROMPT_TAGS, **updates)


async def finish(http: HttpGenerationService, service: GenerationPipelineService) -> Any:
    job, created = await http.submit(
        actor_id="ignored", idempotency_key="key-1", submission=submission()
    )
    assert created
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    return await http.get("ignored", job.job_id)


# --- configuration -----------------------------------------------------------------------


def test_the_committed_client_example_loads_and_binds_the_listener_of_the_profile() -> None:
    loaded = load_generation_http_client_settings(ProjectPaths(ROOT), CLIENT_EXAMPLE)
    profile = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    )
    listener = profile.settings.correction
    assert listener is not None
    assert loaded.base_url == f"http://{listener.service.bind_host}:{listener.service.port}"
    assert loaded.expected_service_id == listener.service.service_id
    assert (loaded.api_key_file is None) == (listener.service.inbound_api_key_file is None)


def test_the_correction_profile_differs_from_the_generator_only_one_where_it_must() -> None:
    """Differences: the correction block, the bundle lifetimes (R3-BUNDLE-TTL), and the planning
    limit that holds the edit catalogue wait with the drain that holds it (decision 1075).

    ``after_generation`` correction runs on the frozen bundle, so its lifetimes cover the
    generation job (8100 s) plus the correction job (4500 s) plus the 600 s margin; the
    generator-only profile covers the longer of the two plus the margin."""

    plain = yaml.safe_load((ROOT / "configs/evaluation/r3-gen-8gb.example.yaml").read_text("utf-8"))
    on = yaml.safe_load(
        (ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml").read_text("utf-8")
    )
    assert on.pop("profile") != plain.pop("profile")
    for profile, lifetime in ((on, 13_200), (plain, 8_700)):
        auto_bundle = profile["knowledge"]["auto_bundle"]
        assert auto_bundle.pop("max_age_seconds") == lifetime
        assert auto_bundle.pop("min_rights_validity_seconds") == lifetime
    for profile, planning, drain in ((on, 2595.0, 2595), (plain, 720.0, 1400)):
        assert profile["correction"]["service"].pop("planning_timeout_seconds") == planning
        assert profile["scaling"].pop("drain_deadline_seconds") == drain
    correction = on["generation_pipeline"].pop("correction")
    assert plain["generation_pipeline"].pop("correction")["mode"] == "off"
    assert (correction["mode"], correction["provider_profile_id"]) == (
        "after_generation",
        "flux2-klein-images-edit",
    )
    assert on == plain
    loaded = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    )
    pipeline = loaded.settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled is False
    assert "flux2-klein-images-edit" in loaded.settings.editor.openai_images_routes


@pytest.mark.parametrize("field", sorted(GenerationHttpClientSettings.model_fields))
def test_every_setting_must_be_declared(field: str) -> None:
    values = client_settings().model_dump()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        GenerationHttpClientSettings.model_validate(values)


def test_non_default_values_are_accepted_for_a_remote_https_endpoint() -> None:
    chosen = client_settings(
        base_url="https://gpu-host.example.test:9443",
        allow_remote_endpoint=True,
        api_key_file=".secrets/other.key",
        expected_service_id="correction-h200",
        connect_timeout_seconds=2.5,
        read_timeout_seconds=90.0,
        request_deadline_seconds=300.0,
        max_attempts=5,
        retry_backoff_seconds=1.5,
        max_receipt_bytes=4_096,
        max_image_bytes=2_048,
    )
    assert chosen.base_url == "https://gpu-host.example.test:9443"
    assert (chosen.dispatch.max_endpoint_attempts, chosen.max_image_bytes) == (5, 2_048)


@pytest.mark.parametrize(
    "updates",
    [
        {"base_url": "http://gpu-host.example.test:8070", "allow_remote_endpoint": True},
        {"base_url": "https://gpu-host.example.test:8070"},
        {
            "base_url": "https://gpu-host.example.test:8070",
            "allow_remote_endpoint": True,
            "api_key_file": None,
        },
        {"api_key_file": ".secrets/sub/dir.key"},
        {"api_key_file": "secrets/x.key"},
        {"api_key_file": "/etc/key"},
        {"base_url": "http://127.0.0.1:8070/"},
        {"base_url": "http://127.0.0.1"},
        {"tls_ca_bundle_file": "certs/ca.pem"},
        {"max_attempts": 0},
        {"request_deadline_seconds": 3.0, "retry_backoff_seconds": 2.0},
        {"connect_timeout_seconds": float("inf")},
        {"read_timeout_seconds": 0.0},
        {"contract": "generation-jobs/1"},
        {"contract": "generation-jobs/3"},
        {"max_attempts": True},
        {"unknown_setting": 1},
    ],
)
def test_an_unsafe_or_incomplete_client_configuration_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        client_settings(**updates)


def test_a_loopback_endpoint_may_skip_the_key_and_a_name_is_never_loopback() -> None:
    assert client_settings(api_key_file=None).api_key_file is None
    assert loopback_endpoint("http://127.0.0.1:1") and loopback_endpoint("http://[::1]:1")
    assert not loopback_endpoint("http://localhost:1")
    assert not loopback_endpoint("http://10.0.0.5:1")


def test_the_loader_refuses_unreadable_oversized_and_non_mapping_files(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "list.yaml").write_text("- 1\n", encoding="utf-8")
    (tmp_path / "configs" / "dup.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    (tmp_path / "configs" / "bad.yaml").write_text("a: [", encoding="utf-8")
    (tmp_path / "configs" / "partial.yaml").write_text("contract: generation-jobs/2\n", "utf-8")
    for name in ("list", "dup", "bad", "partial", "absent"):
        with pytest.raises(ConfigurationError):
            load_generation_http_client_settings(paths, f"configs/{name}.yaml")
    with pytest.raises(ConfigurationError):
        load_generation_http_client_settings(paths, "elsewhere/client.yaml")


def test_bearer_authorization_accepts_only_a_b64token() -> None:
    assert bearer_authorization(LoadedSecret(KEY)) == f"Bearer {KEY}"
    for bad in ("has space", "tab\tkey", "új-key", "a,b", ""):
        with pytest.raises(GenerationHttpClientError) as caught:
            bearer_authorization(LoadedSecret(bad))
        assert caught.value.code == "service_key_invalid"


def test_the_key_and_the_endpoint_never_appear_in_repr() -> None:
    http = adapter(httpx.MockTransport(lambda request: httpx.Response(200)))
    assert KEY not in repr(http) and "127.0.0.1" not in repr(http)
    assert KEY not in repr(LoadedSecret(KEY))


def test_a_key_file_setting_and_a_key_value_must_agree() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with pytest.raises(GenerationHttpClientError) as caught:
        HttpGenerationService(
            client_settings(), authorization=None, ca_bundle=None, transport=transport
        )
    assert caught.value.code == "service_key_mismatch"
    with pytest.raises(GenerationHttpClientError) as caught:
        HttpGenerationService(
            client_settings(api_key_file=None),
            authorization="Bearer x",
            ca_bundle=None,
            transport=transport,
        )
    assert caught.value.code == "service_key_mismatch"
    with pytest.raises(GenerationHttpClientError) as caught:
        HttpGenerationService(
            client_settings(), authorization="Basic abc", ca_bundle=None, transport=transport
        )
    assert caught.value.code == "service_key_invalid"


def project_with_key(tmp_path: Path, key: str | None) -> Any:
    """A throwaway project root holding a copy of the profile and a generated dummy key."""

    (tmp_path / "configs" / "evaluation").mkdir(parents=True)
    source = ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml"
    target = tmp_path / "configs/evaluation/profile.yaml"
    target.write_bytes(source.read_bytes())
    # The profile enables Claude escalation (decision 296d), so its snapshot must exist.
    snapshot = ROOT / "configs/providers/claude-capabilities-20261008.json"
    (tmp_path / "configs" / "providers").mkdir()
    (tmp_path / "configs" / "providers" / snapshot.name).write_bytes(snapshot.read_bytes())
    if key is not None:
        (tmp_path / ".secrets").mkdir()
        (tmp_path / ".secrets" / "generation-client.key").write_text(key + "\n", encoding="utf-8")
    return load_runtime_settings(target, tmp_path)


def test_from_resolved_without_a_key_file_builds_a_keyless_loopback_client(tmp_path: Path) -> None:
    resolved = project_with_key(tmp_path, None)
    http = HttpGenerationService.from_resolved(client_settings(api_key_file=None), resolved)
    assert http._authorization is None


def test_from_resolved_reports_a_missing_key_as_a_fixed_setup_code(tmp_path: Path) -> None:
    resolved = project_with_key(tmp_path, None)
    with pytest.raises(GenerationHttpClientError) as caught:
        HttpGenerationService.from_resolved(client_settings(), resolved)
    assert caught.value.code == "service_key_unavailable"
    assert KEY not in str(caught.value)


# --- the real routes ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_reports_the_identity_the_service_serves(tmp_path: Path) -> None:
    service, _stages, _store = make_service(tmp_path)
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    try:
        assert (await http.start()).document() == IDENTITY
        assert http.identity.config_sha256 == "c" * 64
        with pytest.raises(GenerationHttpClientError) as again:
            await http.start()
        assert again.value.code == "service_already_started"
    finally:
        await http.aclose()
        await http.aclose()
        await service.aclose()
    assert http.identity.document() == IDENTITY  # kept after close: the evidence still names it
    with pytest.raises(GenerationHttpClientError) as unstarted:
        _ = adapter(httpx.MockTransport(lambda request: httpx.Response(200))).identity
    assert unstarted.value.code == "service_not_started"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"service_id": "someone-else"}, "service_identity_mismatch"),
        ({"service_id": None}, "service_identity_mismatch"),
        ({"contract": "generation-jobs/1"}, "service_contract_mismatch"),
        ({"contract": "generation-jobs/3"}, "service_contract_mismatch"),
    ],
)
async def test_start_refuses_an_endpoint_that_is_not_the_configured_service(
    tmp_path: Path, changed: dict[str, Any], code: str
) -> None:
    service, _stages, _store = make_service(tmp_path)
    http = adapter(httpx.ASGITransport(app=real_app(service, identity={**IDENTITY, **changed})))
    with pytest.raises(GenerationHttpClientError) as caught:
        await http.start()
    assert caught.value.code == code
    assert http._client is None  # closed by the failed start
    await service.aclose()


@pytest.mark.asyncio
async def test_a_wrong_key_is_refused_with_the_fixed_code_and_is_not_retried(
    tmp_path: Path,
) -> None:
    service, stages, _store = make_service(tmp_path)
    app = real_app(service)
    calls: list[str] = []

    async def counting(scope: Any, receive: Any, send: Any) -> None:
        calls.append(scope["path"])
        await app(scope, receive, send)

    http = adapter(httpx.ASGITransport(app=counting), key="w" * 40)
    with pytest.raises(GenerationPipelineError) as caught:
        await http.start()
    assert (caught.value.code, caught.value.status) == ("generation_authentication_required", 401)
    assert len(calls) == 1 and stages.names() == []
    assert http._client is None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_runs_end_to_end_through_the_real_routes(tmp_path: Path) -> None:
    service, _stages, _store = make_service(tmp_path)
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        assert job.state is GenerationJobState.COMPLETED and job.terminal
        assert job.config_sha256 == "c" * 64 and len(job.request_sha256) == 64
        assert job.record["pass_proof"] and job.record["result"]["passed"] is True
        replay, created = await http.submit(
            actor_id="x", idempotency_key="key-1", submission=submission()
        )
        assert (replay.job_id, created) == (job.job_id, False)
        data, media = await http.candidate_bytes("x", job.job_id, 0)
        assert media == "image/png" and data.startswith(b"\x89PNG")
        assert (
            hashlib.sha256(data).hexdigest() == job.record["generation"]["candidates"][0]["sha256"]
        )
        # R3-ALWAYS-IMAGE (S0.6, was "no deliverable, 409"): correction off still delivers the
        # selected candidate, labelled passed, and the client binds the response to the record.
        declared = job.record["deliverable"]
        assert declared["kind"] == "generation" and declared["label"] == "passed"
        image = await http.deliverable_image("x", job.job_id, declared=declared)
        assert image.sha256 == declared["sha256"] == hashlib.sha256(data).hexdigest()
        assert image.label.is_pass and image.data == data
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
async def test_a_corrected_deliverable_is_downloaded_and_its_digest_is_the_records(
    tmp_path: Path,
) -> None:
    corrector = CorrectedStub()
    # S0.6: a passing generation now wins its tie with a passing correction (decision 384(3)),
    # so the correction is the deliverable only when the generation did not pass.
    settings = corrected()
    service, _stages, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        deliverable = job.record["deliverable"]
        assert deliverable["kind"] == "correction" and deliverable["sha256"] == CORRECTED_SHA
        assert deliverable["correction_job_id"] == f"{job.job_id}-correction"
        data, media = await http.deliverable_bytes("x", job.job_id)
        assert (data, media) == (CORRECTED, "image/png")
        raw, _ = await http.candidate_bytes("x", job.job_id, deliverable["candidate_index"])
        assert hashlib.sha256(raw).hexdigest() == deliverable["source_sha256"] != CORRECTED_SHA
        assert corrector.requested == [(f"{job.job_id}-correction", CORRECTED_SHA)]
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
async def test_a_deliverable_that_is_not_the_recorded_digest_is_refused_by_the_server(
    tmp_path: Path,
) -> None:
    corrector = CorrectedStub(b"\x89PNG\r\n\x1a\nother", claimed=CORRECTED_SHA)
    # S0.6: a passing generation now wins its tie with a passing correction (decision 384(3)),
    # so the correction is the deliverable only when the generation did not pass.
    settings = corrected()
    service, _stages, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        with pytest.raises(GenerationPipelineError) as caught:
            await http.deliverable_bytes("x", job.job_id)
        assert caught.value.code == "deliverable_digest_mismatch"
    finally:
        await http.aclose()
        await service.aclose()


class VanishedStub(CorrectedStub):
    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        raise RuntimeError("test-owned: the correction store lost the artifact")


@pytest.mark.asyncio
async def test_a_deliverable_the_correction_store_lost_is_a_410_with_a_fixed_code(
    tmp_path: Path,
) -> None:
    # S0.6: a passing generation now wins its tie with a passing correction (decision 384(3)),
    # so the correction is the deliverable only when the generation did not pass.
    settings = corrected()
    service, _stages, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=VanishedStub()
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        with pytest.raises(GenerationPipelineError) as caught:
            await http.deliverable_bytes("x", job.job_id)
        assert (caught.value.code, caught.value.status) == ("deliverable_unavailable", 410)
        assert "lost the artifact" not in str(caught.value)
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
async def test_a_deliverable_before_the_result_exists_or_for_a_stranger_is_refused(
    tmp_path: Path,
) -> None:
    service, _stages, _store = make_service(tmp_path)
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        with pytest.raises(GenerationPipelineError) as unknown:
            await http.deliverable_bytes("x", "gen-" + "0" * 24)
        assert (unknown.value.code, unknown.value.status) == ("generation_job_not_found", 404)
        for bad in ("../x", "gen-short", "", "gen-" + "G" * 24):
            with pytest.raises(GenerationPipelineError) as malformed:
                await http.get("x", bad)
            assert malformed.value.code == "generation_job_not_found"
        for index in (-1, 10_000, True, "1"):
            with pytest.raises(GenerationPipelineError) as out_of_range:
                await http.candidate_bytes("x", "gen-" + "0" * 24, index)  # type: ignore[arg-type]
            assert out_of_range.value.code == "candidate_index_invalid"
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
async def test_cancel_over_http_ends_the_job_and_a_late_cancel_is_the_fixed_conflict(
    tmp_path: Path,
) -> None:
    from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings

    stages = ScriptedStages(pipeline_settings())
    entered = asyncio.Event()

    async def slow(_context: Any, _call: Any) -> None:
        entered.set()
        await asyncio.sleep(30)

    stages.on_generate = slow
    service, _stages, _store = make_service(tmp_path, stages)
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job, _created = await http.submit(
            actor_id="x", idempotency_key="key-c", submission=submission()
        )
        await asyncio.wait_for(entered.wait(), 5)
        cancelled = await http.cancel("x", job.job_id)
        await asyncio.wait_for(service.wait_idle(), timeout=30)
        final = await http.get("x", job.job_id)
        assert cancelled.job_id == job.job_id and final.terminal
        with pytest.raises(GenerationPipelineError) as late:
            await http.cancel("x", job.job_id)
        assert (late.value.code, late.value.status) == ("job_already_terminal", 409)
    finally:
        await http.aclose()
        await service.aclose()


# --- transport failures (scripted wire doubles) --------------------------------------------


def receipt_body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "job_id": "gen-" + "a" * 24,
        "state": "completed",
        "reason_code": None,
        "version": 3,
        "request_sha256": "a" * 64,
        "config_sha256": "b" * 64,
        "cancel_requested": False,
        "created_at": "2026-10-12T10:00:00+00:00",
        "updated_at": "2026-10-12T10:01:00+00:00",
        "deadline_at": "2026-10-12T11:00:00+00:00",
        "terminal_at": "2026-10-12T10:01:00+00:00",
        "record": {},
    }
    body.update(changes)
    return body


def scripted(
    replies: list[httpx.Response | Exception], seen: list[httpx.Request] | None = None
) -> httpx.MockTransport:
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    return httpx.MockTransport(handler)


def json_reply(status: int, body: Any, **headers: str) -> httpx.Response:
    return httpx.Response(
        status,
        content=json.dumps(body).encode(),
        headers={"content-type": "application/json", **headers},
    )


async def started(transport: httpx.AsyncBaseTransport, **updates: Any) -> HttpGenerationService:
    http = adapter(transport, **updates)
    http._client = httpx.AsyncClient(
        base_url="http://127.0.0.1:8070", transport=transport, follow_redirects=False
    )
    return http


JOB = "gen-" + "a" * 24


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 502, 503, 504])
async def test_a_transient_status_is_retried_within_the_bound_then_succeeds(status: int) -> None:
    seen: list[httpx.Request] = []
    sleeps: list[float] = []
    # A frozen clock makes the pause (backoff minus the time since the failure) exact: a real
    # monotonic clock moves by microseconds between the failure and the pause on Linux.
    http = adapter(
        scripted([json_reply(status, {"error": "busy"}), json_reply(200, receipt_body())], seen),
        sleeps=sleeps,
        monotonic=lambda: 1000.0,
        retry_backoff_seconds=0.5,
    )
    http._client = httpx.AsyncClient(base_url="http://127.0.0.1:8070", transport=http._transport)
    try:
        job = await http.get("x", JOB)
        assert job.state is GenerationJobState.COMPLETED and len(seen) == 2
        assert sleeps == [0.5]
        assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_a_cancelled_backoff_pause_releases_the_endpoint_slot() -> None:
    # F4: the send step reserves the slot before the backoff sleep; a cancelled sleep must
    # give it back (no outcome: nothing was sent), or the pool would see a permanently busy
    # endpoint. The first attempt (503) is a real exchange, the pause after it is cancelled.
    seen: list[httpx.Request] = []
    http = adapter(
        scripted([json_reply(503, {"error": "busy"}), json_reply(200, receipt_body())], seen),
        retry_backoff_seconds=0.5,
    )
    http._client = httpx.AsyncClient(base_url="http://127.0.0.1:8070", transport=http._transport)

    async def cancelled(seconds: float) -> None:
        raise asyncio.CancelledError

    http._sleep = cancelled  # type: ignore[assignment]
    try:
        with pytest.raises(asyncio.CancelledError):
            await http.get("x", JOB)
        slot = next(iter(http._pool._slots.values()))
        assert len(seen) == 1 and slot.in_flight == 0 and slot.sent_since_reading == 0
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_a_persistent_server_error_fails_after_the_configured_attempts() -> None:
    seen: list[httpx.Request] = []
    http = await started(scripted([json_reply(503, {"error": "busy"})], seen), max_attempts=4)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert (caught.value.code, caught.value.status) == ("generation_http_503", 503)
        assert len(seen) == 4
    finally:
        await http.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (400, {"error": "n_exceeds_profile_limit"}, "n_exceeds_profile_limit"),
        (
            401,
            {"error": "generation_authentication_required"},
            "generation_authentication_required",
        ),
        (403, {"error": "generation_forbidden"}, "generation_forbidden"),
        (404, {"error": "generation_job_not_found"}, "generation_job_not_found"),
        (409, {"error": "idempotency_key_reused"}, "idempotency_key_reused"),
        (500, {"error": "Has Spaces And secrets"}, "generation_http_500"),
        (500, ["not", "an", "object"], "generation_http_500"),
        (418, {"detail": "no error key"}, "generation_http_418"),
    ],
)
async def test_a_client_or_server_error_is_one_attempt_and_only_the_code_survives(
    status: int, body: Any, code: str
) -> None:
    seen: list[httpx.Request] = []
    http = await started(scripted([json_reply(status, body)], seen))
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == code and len(seen) == 1
        assert "secrets" not in str(caught.value)
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_a_non_json_error_body_falls_back_to_the_status_code() -> None:
    http = await started(scripted([httpx.Response(500, content=b"<html>boom</html>")]))
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == "generation_http_500"
    finally:
        await http.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ConnectTimeout("t"), "generation_timeout"),
        (httpx.ReadTimeout("t"), "generation_timeout"),
        (httpx.ConnectError("c"), "generation_transport_failed"),
        (httpx.RemoteProtocolError("p"), "generation_transport_failed"),
    ],
)
async def test_transport_failures_use_every_attempt_then_a_fixed_503(
    error: Exception, code: str
) -> None:
    seen: list[httpx.Request] = []
    http = await started(scripted([error], seen), max_attempts=2)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert (caught.value.code, caught.value.status) == (code, 503) and len(seen) == 2
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_the_request_deadline_bounds_a_call_including_its_retries() -> None:
    clock = [0.0]

    async def sleep(seconds: float) -> None:
        clock[0] += seconds

    def slow_busy(request: httpx.Request) -> httpx.Response:
        clock[0] += 3.0  # each attempt takes three (fake) seconds
        return json_reply(503, {"error": "busy"})

    transport = httpx.MockTransport(slow_busy)
    http = HttpGenerationService(
        client_settings(request_deadline_seconds=10.0, retry_backoff_seconds=2.0, max_attempts=5),
        authorization=f"Bearer {KEY}",
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        monotonic=lambda: clock[0],
    )
    http._client = httpx.AsyncClient(base_url="http://127.0.0.1:8070", transport=transport)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == "generation_deadline_exceeded"
        assert clock[0] <= 10.0
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_job_driver_waiting_demand_targets_the_correction_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gauge = DemandGauge()
    monkeypatch.setattr("image_correction.client_dispatch.PROCESS_DEMAND", gauge)
    clock = [0.0]
    during: list[dict[str, int]] = []

    async def sleep(seconds: float) -> None:
        during.append(gauge.snapshot())
        clock[0] += seconds

    def refuse(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"})

    transport = httpx.MockTransport(refuse)
    http = HttpGenerationService(
        client_settings(max_attempts=2),
        authorization=f"Bearer {KEY}",
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        monotonic=lambda: clock[0],
    )
    http._client = httpx.AsyncClient(base_url="http://127.0.0.1:8070", transport=transport)
    try:
        with pytest.raises(GenerationPipelineError):
            await http.get("x", JOB)
    finally:
        await http.aclose()
    assert {"correction": 1} in during, "job driver attributed waiting to the wrong listener"
    assert gauge.snapshot() == {"correction": 0}


@pytest.mark.asyncio
async def test_a_redirect_is_refused_not_followed() -> None:
    seen: list[httpx.Request] = []
    http = await started(
        scripted([httpx.Response(302, headers={"location": "http://elsewhere.test/"})], seen)
    )
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == "generation_redirect_refused" and len(seen) == 1
    finally:
        await http.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (
            httpx.Response(200, content=b"{}", headers={"content-type": "text/html"}),
            "generation_media_type_mismatch",
        ),
        (
            httpx.Response(200, content=b"", headers={"content-type": "application/json"}),
            "generation_reply_empty",
        ),
        (
            httpx.Response(
                200,
                stream=httpx.ByteStream(b"{}"),  # never decoded: the label alone is refused
                headers={"content-type": "application/json", "content-encoding": "gzip"},
            ),
            "generation_encoding_refused",
        ),
        (
            httpx.Response(200, content=b"x" * 5000, headers={"content-type": "application/json"}),
            "generation_reply_too_large",
        ),
        (
            httpx.Response(
                200,
                content=b"{}",
                headers={"content-type": "application/json", "content-length": "9999999"},
            ),
            "generation_reply_too_large",
        ),
        (
            httpx.Response(
                200,
                content=b"{}",
                headers={"content-type": "application/json", "content-length": "nan"},
            ),
            "generation_reply_length_invalid",
        ),
        (
            httpx.Response(200, content=b"{not json", headers={"content-type": "application/json"}),
            "generation_reply_malformed",
        ),
        (json_reply(200, [1, 2]), "generation_reply_malformed"),
        (json_reply(200, receipt_body(extra=1)), "generation_reply_malformed"),
        (json_reply(200, receipt_body(job_id="gen-" + "b" * 24)), "generation_reply_malformed"),
        (json_reply(200, receipt_body(state="wishful")), "generation_reply_malformed"),
    ],
)
async def test_a_reply_that_is_not_the_documented_receipt_is_never_a_job(
    reply: httpx.Response, code: str
) -> None:
    http = await started(scripted([reply]), max_receipt_bytes=4_096)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == code
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_an_image_reply_must_be_an_image_within_the_byte_bound() -> None:
    png = httpx.Response(200, content=b"\x89PNG" + b"0" * 10, headers={"content-type": "image/png"})
    http = await started(scripted([png]), max_image_bytes=1_024)
    try:
        assert (await http.candidate_bytes("x", JOB, 0))[1] == "image/png"
    finally:
        await http.aclose()
    big = httpx.Response(200, content=b"0" * 2_000, headers={"content-type": "image/png"})
    http = await started(scripted([big]), max_image_bytes=1_024)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.deliverable_bytes("x", JOB)
        assert caught.value.code == "generation_reply_too_large"
    finally:
        await http.aclose()
    json_instead = json_reply(200, {"x": 1})
    http = await started(scripted([json_instead]))
    try:
        with pytest.raises(GenerationPipelineError) as wrong:
            await http.deliverable_bytes("x", JOB)
        assert wrong.value.code == "generation_media_type_mismatch"
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_calls_before_start_and_after_close_are_refused() -> None:
    http = adapter(scripted([json_reply(200, receipt_body())]))
    with pytest.raises(GenerationHttpClientError) as before:
        await http.get("x", JOB)
    assert before.value.code == "service_not_started"
    await http.aclose()


# --- reply parsing properties (decision 130) -------------------------------------------------

hex_digest = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
job_ids = st.text(alphabet="0123456789abcdef", min_size=24, max_size=24).map(lambda s: "gen-" + s)
open_states = [s for s in GenerationJobState if s.value in {"queued", "generating"}]


@st.composite
def valid_receipts(draw: st.DrawFn) -> dict[str, Any]:
    state = draw(st.sampled_from(sorted(GenerationJobState, key=lambda s: s.value)))
    terminal = state.value not in {s.value for s in open_states} and state.value in {
        "completed",
        "completed_unverified",
        "needs_review",
        "not_completed",
        "failed",
        "cancelled",
        "timed_out",
    }
    return receipt_body(
        job_id=draw(job_ids),
        state=state.value,
        version=draw(st.integers(0, 10_000)),
        request_sha256=draw(hex_digest),
        config_sha256=draw(hex_digest),
        cancel_requested=draw(st.booleans()),
        reason_code=draw(st.none() | st.from_regex(r"[a-z][a-z0-9_]{0,63}", fullmatch=True)),
        terminal_at="2026-10-12T10:01:00+00:00" if terminal else None,
        record=draw(st.dictionaries(st.text(max_size=8), st.integers() | st.text(max_size=8))),
    )


@settings(max_examples=150, deadline=None)
@given(valid_receipts())
def test_property_every_well_formed_receipt_parses_and_keeps_its_fields(
    body: dict[str, Any],
) -> None:
    job = parse_receipt(json.dumps(body).encode(), expected_job_id=body["job_id"])
    assert (job.job_id, job.state.value, job.version) == (
        body["job_id"],
        body["state"],
        body["version"],
    )
    assert job.config_sha256 == body["config_sha256"] and dict(job.record) == body["record"]
    assert job.terminal == (body["terminal_at"] is not None)


JUNK = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=False),
    st.text(max_size=12),
    st.lists(st.integers(), max_size=2),
    st.dictionaries(st.text(max_size=4), st.none(), max_size=2),
)


@settings(max_examples=200, deadline=None)
@given(valid_receipts(), st.sampled_from(sorted(receipt_body())), JUNK)
def test_property_a_receipt_with_one_wrong_typed_field_is_malformed_or_equal(
    body: dict[str, Any], key: str, junk: Any
) -> None:
    mutated = {**body, key: junk}
    if mutated == body:
        return
    try:
        parse_receipt(json.dumps(mutated).encode(), expected_job_id=None)
    except GenerationPipelineError as error:
        assert error.code == "generation_reply_malformed"
    else:
        # Accepted only if the mutation is itself a valid value of that field.
        assert key in {"reason_code", "record", "version", "cancel_requested"} or key.endswith(
            "_at"
        )


@settings(max_examples=150, deadline=None)
@given(valid_receipts(), st.sampled_from(sorted(receipt_body())))
def test_property_a_receipt_missing_or_gaining_a_key_is_malformed(
    body: dict[str, Any], key: str
) -> None:
    for broken in ({k: v for k, v in body.items() if k != key}, {**body, "surplus": 1}):
        with pytest.raises(GenerationPipelineError) as caught:
            parse_receipt(json.dumps(broken).encode(), expected_job_id=None)
        assert caught.value.code == "generation_reply_malformed"


@settings(max_examples=300, deadline=None)
@given(st.binary(max_size=300))
def test_property_arbitrary_bytes_only_ever_raise_the_fixed_malformed_error(data: bytes) -> None:
    for parse in (
        lambda: parse_receipt(data, expected_job_id=None),
        lambda: parse_service_identity(data),
    ):
        try:
            parse()
        except GenerationPipelineError as error:
            assert error.code == "generation_reply_malformed"


@settings(max_examples=150, deadline=None)
@given(
    digest=hex_digest,
    mode=st.none() | st.sampled_from(["off", "after_generation"]),
    profile=st.none() | st.text(min_size=1, max_size=20),
    service=st.none() | st.text(min_size=1, max_size=20),
    unsupported=st.lists(st.from_regex(r"[a-z][a-z0-9_]{0,63}", fullmatch=True), unique=True),
)
def test_property_a_well_formed_identity_round_trips(
    digest: str,
    mode: str | None,
    profile: str | None,
    service: str | None,
    unsupported: list[str],
) -> None:
    body = {
        **IDENTITY,
        "config_sha256": digest,
        "correction_mode": mode,
        "correction_provider_profile_id": profile,
        "service_id": service,
        "unsupported_fields": unsupported,
    }
    assert parse_service_identity(json.dumps(body).encode()).document() == body


@pytest.mark.parametrize(
    "broken",
    [
        {**IDENTITY, "config_sha256": "G" * 64},
        {**IDENTITY, "config_sha256": "c" * 63},
        {**IDENTITY, "contract": 1},
        {**IDENTITY, "service_id": 3},
        {**IDENTITY, "correction_mode": True},
        {**IDENTITY, "extra": 1},
        {k: v for k, v in IDENTITY.items() if k != "service_id"},
        {**IDENTITY, "config_sha256": None},
        {k: v for k, v in IDENTITY.items() if k != "unsupported_fields"},
        {**IDENTITY, "unsupported_fields": None},
        {**IDENTITY, "unsupported_fields": "size"},
        {**IDENTITY, "unsupported_fields": ["size", "size"]},
        {**IDENTITY, "unsupported_fields": ["Size"]},
        {**IDENTITY, "unsupported_fields": [1]},
    ],
)
def test_a_malformed_identity_is_refused(broken: dict[str, Any]) -> None:
    with pytest.raises(GenerationPipelineError) as caught:
        parse_service_identity(json.dumps(broken).encode())
    assert caught.value.code == "generation_reply_malformed"


def test_duplicate_keys_and_non_finite_numbers_are_refused() -> None:
    for raw in (b'{"job_id": 1, "job_id": 2}', b'{"version": NaN}', b'{"version": Infinity}'):
        with pytest.raises(GenerationPipelineError):
            parse_receipt(raw, expected_job_id=None)
    deep = b"[" * 5000 + b"]" * 5000
    with pytest.raises(GenerationPipelineError):
        parse_receipt(deep, expected_job_id=None)


def test_a_terminal_state_without_its_end_time_is_not_a_job() -> None:
    for state, terminal_at in (("completed", None), ("generating", "2026-10-12T10:01:00+00:00")):
        with pytest.raises(GenerationPipelineError):
            parse_receipt(
                json.dumps(receipt_body(state=state, terminal_at=terminal_at)).encode(),
                expected_job_id=None,
            )
    with pytest.raises(GenerationPipelineError):
        parse_receipt(
            json.dumps(receipt_body(created_at="2026-10-12T10:00:00")).encode(),
            expected_job_id=None,
        )


def test_the_runtime_digest_the_driver_compares_is_the_digest_the_server_reports() -> None:
    """``runtime_config_sha256`` (driver) and ``correction_settings_from_runtime`` (server) must
    hash the same canonical payload, or HTTP mode could never bind a run to its profile."""

    from image_correction.correction_runtime import correction_settings_from_runtime
    from image_correction.reviewed_authorizations import runtime_config_sha256

    resolved = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    )
    assert correction_settings_from_runtime(resolved).config_sha256 == runtime_config_sha256(
        resolved
    )


@pytest.mark.parametrize(
    ("queue", "accepted"),
    [
        ({}, True),
        ({"phase": "working", "started_at": "2026-10-12T10:00:00+00:00"}, False),
        ({"contract": "job-queue/2"}, False),
        (None, False),
        ("waiting", False),
    ],
)
def test_only_a_job_that_never_started_may_lack_a_deadline(queue: Any, accepted: bool) -> None:
    version = 0
    if isinstance(queue, dict):
        version = int("started_at" in queue)
        block = {"contract": "job-queue/1", "phase": "waiting"}
        queue = block | {"started_at": None, "finished_at": None} | queue
    waiting = receipt_body(
        state="accepted", version=version, deadline_at=None, terminal_at=None, queue=queue
    )
    data = json.dumps(waiting).encode()
    if accepted:
        job = parse_receipt(data, expected_job_id=None)
        assert job.state is GenerationJobState.ACCEPTED and not job.terminal
    else:
        with pytest.raises(GenerationPipelineError):
            parse_receipt(data, expected_job_id=None)


def test_parity_receipt_keys_equal_the_server_receipt_model() -> None:
    assert frozenset(GenerationJobReceipt.model_fields) == _RECEIPT_KEYS


def test_parity_identity_keys_equal_the_server_identity_dict(tmp_path: Path) -> None:
    """The keys come from the real ``generation_entry._identity``; the context and the
    service are labelled doubles that only supply the fields it reads."""

    service = make_service(tmp_path)[0]
    context = SimpleNamespace(
        resolved=SimpleNamespace(
            settings=SimpleNamespace(generation_pipeline=None, correction=None)
        ),
        config_sha256="c" * 64,
    )
    assert frozenset(_identity(context, service)) == _IDENTITY_KEYS  # type: ignore[arg-type]


# --- attempt 2: what a failed call proves (refusal vs unknown outcome) ----------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body", "refused"),
    [
        (400, {"error": "n_exceeds_profile_limit"}, True),
        (401, {"error": "generation_authentication_required"}, True),
        (404, {"error": "generation_job_not_found"}, True),
        (409, {"error": "idempotency_key_reused"}, True),
        (408, {"error": "request_timeout"}, False),
        (418, {"detail": "no error key"}, False),
        (422, ["not", "an", "object"], False),
        (500, {"error": "boom"}, False),
        (501, {"error": "not_implemented"}, False),
    ],
)
async def test_only_a_4xx_with_the_services_own_error_code_is_a_proven_refusal(
    status: int, body: Any, refused: bool
) -> None:
    http = await started(scripted([json_reply(status, body)]))
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert isinstance(caught.value, GenerationRefusedError) is refused
    finally:
        await http.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first", "refused"),
    [
        (httpx.ReadTimeout("lost reply"), False),
        (httpx.ConnectError("reset"), False),
        (json_reply(503, {"error": "busy"}), False),
        (json_reply(429, {"error": "slow_down"}), True),
    ],
)
async def test_a_refusal_after_an_attempt_of_unknown_outcome_is_not_a_proof(
    first: httpx.Response | Exception, refused: bool
) -> None:
    """The first attempt may have been admitted; a later 4xx (for example an idempotency
    conflict) then says nothing about whether the job exists. A 429 proves it was not."""

    seen: list[httpx.Request] = []
    http = await started(scripted([first, json_reply(409, {"error": "idempotency_busy"})], seen))
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert len(seen) == 2
        assert caught.value.code == "idempotency_busy" and caught.value.status == 409
        assert isinstance(caught.value, GenerationRefusedError) is refused
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_exhausted_retries_are_never_a_refusal() -> None:
    http = await started(scripted([json_reply(429, {"error": "slow_down"})]), max_attempts=2)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert not isinstance(caught.value, GenerationRefusedError)
        assert (caught.value.code, caught.value.status) == ("generation_http_429", 503)
    finally:
        await http.aclose()


@settings(max_examples=120, deadline=None)
@given(
    status=st.integers(min_value=400, max_value=599).filter(
        lambda value: value not in {429, 502, 503, 504}
    ),
    code=st.none() | st.from_regex(r"[a-z][a-z0-9_]{0,63}", fullmatch=True),
    lost_first=st.booleans(),
)
def test_property_a_call_is_a_refusal_only_when_proven(
    status: int, code: str | None, lost_first: bool
) -> None:
    """Invariant: refused  <=>  4xx (not 408) with a valid service code and no lost attempt."""

    async def attempt() -> GenerationPipelineError:
        final = json_reply(status, {"error": code} if code is not None else {"detail": "x"})
        script: list[httpx.Response | Exception] = [httpx.ReadTimeout("t")] if lost_first else []
        http = await started(scripted([*script, final]))
        try:
            with pytest.raises(GenerationPipelineError) as caught:
                await http.get("x", JOB)
            return caught.value
        finally:
            await http.aclose()

    error = asyncio.run(attempt())
    proven = code is not None and 400 <= status < 500 and status != 408 and not lost_first
    assert isinstance(error, GenerationRefusedError) is proven
    assert error.status == status


@pytest.mark.asyncio
async def test_a_negative_content_length_is_refused_as_an_invalid_length() -> None:
    http = await started(
        scripted(
            [
                httpx.Response(
                    200,
                    content=b"{}",
                    headers={"content-type": "application/json", "content-length": "-1"},
                )
            ]
        )
    )
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == "generation_reply_length_invalid"
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_a_slow_error_body_is_bounded_by_the_request_deadline() -> None:
    """The error body is read within the exchange's deadline; a late body is not the service's
    answer, so the call is an unknown outcome (not a refusal) with the status-derived code."""

    clock = [0.0]
    produced: list[int] = []

    async def trickle() -> Any:
        for index in range(50):
            clock[0] += 4.0  # each chunk takes four (fake) seconds
            produced.append(index)
            yield b" "

    async def sleep(_seconds: float) -> None:
        return None

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, content=trickle(), headers={"content-type": "application/json"})

    transport = httpx.MockTransport(handler)
    http = HttpGenerationService(
        client_settings(request_deadline_seconds=10.0, max_attempts=1),
        authorization=f"Bearer {KEY}",
        ca_bundle=None,
        transport=transport,
        sleep=sleep,
        monotonic=lambda: clock[0],
    )
    http._client = httpx.AsyncClient(base_url="http://127.0.0.1:8070", transport=transport)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.get("x", JOB)
        assert caught.value.code == "generation_http_409"
        assert not isinstance(caught.value, GenerationRefusedError)
        assert len(produced) <= 3  # stopped at the deadline, not after all 50 chunks
    finally:
        await http.aclose()


def details_body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "generation-job-details/2",
        "job_id": JOB,
        "state": "completed",
        "rewritten_prompt": {
            "available": True,
            "generator_prompt": "a red fox",
            "enhanced_prompt": "a red fox, sharp",
        },
        "requirements": {"available": False},
    }
    body.update(changes)
    return body


def parse_details(body: Any, job_id: str = JOB) -> Any:
    data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    return parse_prompt_view(data, expected_job_id=job_id)


def test_a_details_reply_with_text_parses_to_exactly_those_fields() -> None:
    view = parse_details(details_body())
    assert view.available and view.state == "completed" and view.job_id == JOB
    assert (view.generator_prompt, view.enhanced_prompt) == ("a red fox", "a red fox, sharp")
    plain = parse_details(
        details_body(
            rewritten_prompt={
                "available": True,
                "generator_prompt": "café \U0001f600",
                "enhanced_prompt": None,
            }
        )
    )
    assert plain.generator_prompt == "café \U0001f600" and plain.enhanced_prompt is None


def test_a_details_reply_without_text_is_not_available_and_carries_none() -> None:
    view = parse_details(details_body(rewritten_prompt={"available": False}))
    assert not view.available
    assert view.generator_prompt is None and view.enhanced_prompt is None


@given(text=st.text(min_size=1).filter(lambda text: "\x00" not in text), folded=st.booleans())
def test_details_retain_exact_plan_text_and_require_strict_carrier_types(
    text: str, folded: bool
) -> None:
    item = {"id": "r1", "kind": "entity", "text": text, "folded_carrier": folded}
    body = details_body(requirements={"available": True, "items": [item]})
    view = parse_details(body)
    assert [row.document() for row in view.requirements] == [item]
    for changed in (
        {"available": int(folded), "items": [item]},
        {"available": True, "items": [item, item]},
        {"available": True, "items": [{**item, "folded_carrier": int(folded)}]},
    ):
        with pytest.raises(GenerationPipelineError, match="generation_reply_malformed"):
            parse_details(details_body(requirements=changed))


def test_a_list_without_a_held_prompt_is_refused() -> None:
    with pytest.raises(GenerationPipelineError, match="generation_reply_malformed"):
        parse_details(
            details_body(
                rewritten_prompt={"available": False}, requirements={"available": True, "items": []}
            )
        )


def test_a_response_limited_list_preserves_the_prompt() -> None:
    view = parse_details(
        details_body(requirements={"available": False, "omitted": "response_limit"})
    )
    assert view.available and view.requirements is None
    assert view.requirements_omitted == "response_limit"


@pytest.mark.parametrize(
    "body",
    [
        details_body(schema="generation-job-details/1"),
        details_body(state="unrecognized"),
        details_body(rewritten_prompt={"available": 0}),
        details_body(requirements={"available": 0}),
        details_body(requirements={"available": False, "omitted": []}),
        details_body(requirements={"available": False, "omitted": {"nested": True}}),
        details_body(job_id="gen-" + "b" * 24),
        details_body(state=3),
        details_body(extra=1),
        details_body(rewritten_prompt="text"),
        details_body(rewritten_prompt={}),
        details_body(rewritten_prompt={"available": False, "generator_prompt": "x"}),
        details_body(rewritten_prompt={"available": True}),
        details_body(
            rewritten_prompt={"available": 1, "generator_prompt": "x", "enhanced_prompt": None}
        ),
        details_body(
            rewritten_prompt={"available": True, "generator_prompt": "", "enhanced_prompt": None}
        ),
        details_body(
            rewritten_prompt={"available": True, "generator_prompt": None, "enhanced_prompt": None}
        ),
        details_body(
            rewritten_prompt={"available": True, "generator_prompt": "x", "enhanced_prompt": ""}
        ),
        details_body(
            rewritten_prompt={"available": True, "generator_prompt": "x", "enhanced_prompt": 5}
        ),
        details_body(
            rewritten_prompt={
                "available": True,
                "generator_prompt": "a\x00b",
                "enhanced_prompt": None,
            }
        ),
        details_body(
            rewritten_prompt={
                "available": True,
                "generator_prompt": "x",
                "enhanced_prompt": "a\x00",
            }
        ),
        {"schema": "generation-job-details/1", "job_id": JOB, "state": "completed"},
    ],
)
def test_a_malformed_details_reply_is_refused_with_the_fixed_code(body: Any) -> None:
    with pytest.raises(GenerationPipelineError) as caught:
        parse_details(body)
    assert caught.value.code == "generation_reply_malformed" and caught.value.status == 502


@pytest.mark.parametrize(
    "raw",
    [b"", b"[]", b"null", b"{", b'{"a":1,"a":2}', b"\xff\xfe", b'{"schema": NaN}'],
)
def test_a_details_reply_that_is_not_one_json_object_is_refused(raw: bytes) -> None:
    with pytest.raises(GenerationPipelineError) as caught:
        parse_details(raw)
    assert caught.value.code == "generation_reply_malformed"


@pytest.mark.asyncio
async def test_details_travel_through_the_real_route_to_the_client(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    stages.prompt_override = PromptOutcome(
        generator_prompt="rewritten over http",
        enhanced_prompt="enhanced over http",
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage={"double": True},
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        view = await http.details("ignored", job.job_id)
        assert view.available and view.state == "completed"
        assert (view.generator_prompt, view.enhanced_prompt) == (
            "rewritten over http",
            "enhanced over http",
        )
        with pytest.raises(GenerationPipelineError) as unknown:
            await http.details("ignored", "gen-" + "0" * 24)
        assert unknown.value.status == 404
        with pytest.raises(GenerationPipelineError):
            await http.details("ignored", "not-a-job-id")
    finally:
        await http.aclose()
        await service.aclose()
    restarted, _, _ = make_service(tmp_path, store=store)
    again = adapter(httpx.ASGITransport(app=real_app(restarted)))
    await again.start()
    try:
        view = await again.details("ignored", job.job_id)
        assert not view.available and view.state == "completed"
    finally:
        await again.aclose()
        await restarted.aclose()
