"""R2 WP12-A1 inbound boundary: per-service key checks, TLS and trusted proxies.

Every credential here is a test-owned dummy written under a test-owned project root in
``.tmp``; no real ``.secrets`` file is read. TLS material is a throwaway certificate
chain generated with ``cryptography``, a declared development dependency.
"""

from __future__ import annotations

import os
import socket
import ssl
import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from test_editor_service import service as editor_service
from test_editor_service import tracker
from test_sam3_service import FakeAdapter, config
from test_sam3_service import response as sam_response
from wp12_tls_material import (
    issue_loopback_leaf,
    new_authority,
    pem_certificate,
    pem_key,
    self_signed_pair,
    write_owned,
)

import image_correction.correction_production as production_module
import image_correction.managed_service_server as server_module
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_server import compose_curator_service
from image_correction.paths import ProjectPaths
from image_correction.sam3_service import Sam3ManagedService
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.service_boundary import (
    MIN_INBOUND_KEY_CHARACTERS,
    GatewayKeyActorAuthorizer,
    InboundKeyMiddleware,
    InboundSecurity,
    ServiceBoundaryError,
    gateway_key_request_authorizer,
    load_inbound_security,
    wrap_inbound_app,
)
from tests.support.embedding_service_profile import swap_in_managed_knowledge_embedding
from tests.support.signal_doubles import signal_settings

DUMMY_KEY = "test-owned-dummy-inbound-key-" + "a" * 16
WRONG_KEY = "test-owned-dummy-inbound-key-" + "b" * 16


@pytest.fixture(autouse=True)
def test_owned_windows_acl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never inspect a host ACL; the dummy files are owned by this test."""

    if os.name == "nt":
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(
                lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000", "S-1-5-21-1000")
            ),
        )


def owned_root(project_tmp: Path) -> Path:
    root = project_tmp / "owned-root"
    (root / ".secrets").mkdir(parents=True, exist_ok=True)
    return root


def write_secret(root: Path, name: str, value: bytes) -> str:
    path = root / ".secrets" / name
    path.write_bytes(value)
    if os.name == "posix":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return f".secrets/{name}"


def tls_settings(
    mode: str = "none",
    certificate: str | None = None,
    key: str | None = None,
    proxies: tuple[str, ...] = (),
) -> SimpleNamespace:
    return SimpleNamespace(
        mode=mode,
        certificate_file=certificate,
        private_key_file=key,
        trusted_proxy_addresses=proxies,
    )


def self_signed(root: Path, stem: str = "service") -> tuple[str, str]:
    """Write a throwaway loopback certificate chain and key under the test-owned root."""

    return self_signed_pair(root, stem)


def test_loading_rejects_missing_short_and_malformed_material(project_tmp: Path) -> None:
    root = owned_root(project_tmp)
    paths = ProjectPaths(root)
    with pytest.raises(ServiceBoundaryError, match="key is unavailable"):
        load_inbound_security(paths, inbound_api_key_file=".secrets/absent", tls=tls_settings())
    short = write_secret(root, "short.key", b"x" * (MIN_INBOUND_KEY_CHARACTERS - 1))
    with pytest.raises(ServiceBoundaryError, match="length policy"):
        load_inbound_security(paths, inbound_api_key_file=short, tls=tls_settings())
    good = write_secret(root, "good.key", DUMMY_KEY.encode() + b"\n")
    security = load_inbound_security(paths, inbound_api_key_file=good, tls=tls_settings())
    assert security.bearer_authorization() == b"Bearer " + DUMMY_KEY.encode()
    assert DUMMY_KEY not in repr(security)
    assert security.uvicorn_kwargs() == {
        "ssl_certfile": None,
        "ssl_keyfile": None,
        "proxy_headers": False,
    }
    spaced = InboundSecurity(tls_mode="none", api_key=LoadedSecret("has space " + "k" * 32))
    with pytest.raises(ServiceBoundaryError, match="Bearer token"):
        spaced.bearer_authorization()
    with pytest.raises(ServiceBoundaryError, match="TLS mode"):
        load_inbound_security(paths, inbound_api_key_file=None, tls=tls_settings("mutual"))
    with pytest.raises(ServiceBoundaryError, match="files are unavailable"):
        load_inbound_security(
            paths,
            inbound_api_key_file=None,
            tls=tls_settings("service", ".secrets/none.crt", ".secrets/none.key"),
        )
    garbage_cert = write_secret(root, "garbage.crt", b"not a certificate")
    garbage_key = write_secret(root, "garbage.key", b"not a key")
    with pytest.raises(ServiceBoundaryError, match="certificate or key is invalid"):
        load_inbound_security(
            paths,
            inbound_api_key_file=None,
            tls=tls_settings("service", garbage_cert, garbage_key),
        )
    with pytest.raises(ServiceBoundaryError, match="only in proxy"):
        load_inbound_security(
            paths, inbound_api_key_file=good, tls=tls_settings("none", proxies=("127.0.0.1",))
        )


def test_service_tls_material_is_validated_and_mismatched_keys_fail(project_tmp: Path) -> None:
    root = owned_root(project_tmp)
    certificate, key = self_signed(root)
    _, other_key = self_signed(root, "other")
    security = load_inbound_security(
        ProjectPaths(root), inbound_api_key_file=None, tls=tls_settings("service", certificate, key)
    )
    assert security.uvicorn_kwargs() == {
        "ssl_certfile": str((root / certificate).resolve()),
        "ssl_keyfile": str((root / key).resolve()),
        "proxy_headers": False,
    }
    with pytest.raises(ServiceBoundaryError, match="certificate or key is invalid"):
        load_inbound_security(
            ProjectPaths(root),
            inbound_api_key_file=None,
            tls=tls_settings("service", certificate, other_key),
        )


def test_encrypted_private_key_is_rejected_without_prompting(project_tmp: Path) -> None:
    """QA P3-3: an encrypted key fails the preflight at once instead of waiting on a prompt."""

    root = owned_root(project_tmp)
    authority = new_authority("encrypted test CA")
    leaf, key = issue_loopback_leaf(authority)
    certificate = write_owned(root, ".secrets/enc.crt", leaf + pem_certificate(authority))
    encrypted = write_owned(root, ".secrets/enc.key", pem_key(key, b"test-owned-passphrase"))
    outcome: list[BaseException | None] = []

    def attempt() -> None:
        try:
            load_inbound_security(
                ProjectPaths(root),
                inbound_api_key_file=None,
                tls=tls_settings("service", certificate, encrypted),
            )
        except BaseException as error:
            outcome.append(error)
        else:
            outcome.append(None)

    worker = threading.Thread(target=attempt, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(timeout=10)
    assert not worker.is_alive(), "TLS preflight waited on a passphrase"
    assert time.monotonic() - started < 10
    assert len(outcome) == 1 and isinstance(outcome[0], ServiceBoundaryError)
    assert "certificate or key is invalid" in str(outcome[0])
    assert "passphrase" not in str(outcome[0])


@pytest.mark.parametrize(
    "value",
    [
        b"has space " + b"k" * 32,
        b"!" * 40,
        b"k" * 32 + b"=x",
        "é".encode() * 40,
        b"Bearer " + b"k" * 32,
    ],
    ids=["space", "punctuation", "inner-padding", "non-ascii", "scheme-prefix"],
)
def test_inbound_key_grammar_is_enforced_at_load(project_tmp: Path, value: bytes) -> None:
    """QA P3-4: one key grammar for every service, including the raw-header services."""

    root = owned_root(project_tmp)
    key_file = write_secret(root, "grammar.key", value)
    with pytest.raises(ServiceBoundaryError, match="length policy and token grammar"):
        load_inbound_security(ProjectPaths(root), inbound_api_key_file=key_file, tls=tls_settings())


def test_inbound_key_grammar_accepts_token68_padding(project_tmp: Path) -> None:
    root = owned_root(project_tmp)
    # A control character is refused even earlier, by the secret loader itself.
    control = write_secret(root, "control.key", b"k" * 32 + b"\x00")
    with pytest.raises(ServiceBoundaryError, match="key is unavailable"):
        load_inbound_security(ProjectPaths(root), inbound_api_key_file=control, tls=tls_settings())
    value = "A-z0.9_~+/" * 4 + "=="
    key_file = write_secret(root, "padded.key", value.encode())
    security = load_inbound_security(
        ProjectPaths(root), inbound_api_key_file=key_file, tls=tls_settings()
    )
    assert security.raw_authorization() == value
    assert security.bearer_authorization() == b"Bearer " + value.encode()


def echo_app() -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "alive"}

    @app.api_route("/echo", methods=["GET", "POST"])
    async def echo(request: Request) -> dict[str, object]:
        state = request.scope.get("state", {})
        return {
            "actor": state.get("gateway_actor_id"),
            "client": None if request.client is None else request.client.host,
            "scheme": request.url.scheme,
        }

    return app


def keyed(actor_id: str | None = None) -> Any:
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    return wrap_inbound_app(echo_app(), security, bearer=True, actor_id=actor_id)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": f"Bearer {WRONG_KEY}"},
        {"Authorization": DUMMY_KEY},
        {"Authorization": f"bearer {DUMMY_KEY}"},
        {"Authorization": f"Bearer {DUMMY_KEY} "},
    ],
)
def test_bearer_middleware_rejects_missing_wrong_and_malformed_keys(
    headers: dict[str, str],
) -> None:
    with TestClient(keyed()) as client:
        response = client.get("/echo", headers=headers)
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "unauthorized"}}
    assert response.headers["www-authenticate"] == "Bearer"
    assert DUMMY_KEY not in response.text


def test_bearer_middleware_admits_the_key_sets_the_actor_and_keeps_health_public() -> None:
    with TestClient(keyed("knowledge-gateway")) as client:
        assert client.get("/health").status_code == 200
        assert client.head("/health").status_code in {200, 405}
        # Only GET/HEAD /health is public; other methods need the key.
        assert client.post("/health").status_code == 401
        accepted = client.get("/echo", headers={"Authorization": f"Bearer {DUMMY_KEY}"})
    assert accepted.status_code == 200 and accepted.json()["actor"] == "knowledge-gateway"


def test_duplicate_authorization_headers_are_rejected() -> None:
    app = keyed()
    transport = httpx.ASGITransport(app=app)

    async def call() -> httpx.Response:
        async with httpx.AsyncClient(transport=transport, base_url="http://svc") as client:
            request = client.build_request("GET", "/echo")
            request.headers = httpx.Headers(
                [
                    ("authorization", f"Bearer {DUMMY_KEY}"),
                    ("authorization", f"Bearer {DUMMY_KEY}"),
                ]
            )
            return await client.send(request)

    import asyncio

    assert asyncio.run(call()).status_code == 401


def test_websocket_scope_is_closed_by_the_key_middleware() -> None:
    import asyncio

    sent: list[dict[str, object]] = []

    async def downstream(*_args: object) -> None:
        raise AssertionError("websocket must not reach the app")

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    app: Any = downstream
    no_receive: Any = None
    middleware = InboundKeyMiddleware(app, expected_authorization=b"Bearer x")
    asyncio.run(middleware({"type": "websocket", "headers": []}, no_receive, send))
    assert sent == [{"type": "websocket.close", "code": 1008}]
    with pytest.raises(ValueError):
        InboundKeyMiddleware(app, expected_authorization=b"")


def test_proxy_mode_trusts_forwarded_headers_only_from_listed_proxies() -> None:
    import asyncio

    security = InboundSecurity(
        tls_mode="proxy",
        trusted_proxy_addresses=("127.0.0.1",),
        api_key=LoadedSecret(DUMMY_KEY),
    )
    app = wrap_inbound_app(echo_app(), security, bearer=True)
    headers = {
        "Authorization": f"Bearer {DUMMY_KEY}",
        "X-Forwarded-For": "203.0.113.9",
        "X-Forwarded-Proto": "https",
    }

    async def call(client_host: str) -> dict[str, Any]:
        transport = httpx.ASGITransport(app=app, client=(client_host, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://svc") as client:
            return (await client.get("/echo", headers=headers)).json()

    trusted = asyncio.run(call("127.0.0.1"))
    untrusted = asyncio.run(call("198.51.100.7"))
    assert trusted["client"] == "203.0.113.9" and trusted["scheme"] == "https"
    assert untrusted["client"] == "198.51.100.7" and untrusted["scheme"] == "http"
    with pytest.raises(ServiceBoundaryError, match="gateway actor requires"):
        wrap_inbound_app(echo_app(), InboundSecurity(tls_mode="none"), bearer=True, actor_id="a")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


def test_service_tls_serves_https_with_the_key_check_on_loopback(project_tmp: Path) -> None:
    """Run the real uvicorn TLS listener on loopback with a throwaway certificate."""

    root = owned_root(project_tmp)
    certificate, key = self_signed(root)
    key_file = write_secret(root, "inbound.key", DUMMY_KEY.encode())
    security = load_inbound_security(
        ProjectPaths(root),
        inbound_api_key_file=key_file,
        tls=tls_settings("service", certificate, key),
    )
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            wrap_inbound_app(echo_app(), security, bearer=True),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="off",
            ws="none",
            **security.uvicorn_kwargs(),
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert server.started
        trust = ssl.create_default_context(cafile=str(root / certificate))
        with httpx.Client(verify=trust, trust_env=False, timeout=5) as client:
            url = f"https://127.0.0.1:{port}"
            assert client.get(f"{url}/health").status_code == 200
            assert client.get(f"{url}/echo").status_code == 401
            ok = client.get(f"{url}/echo", headers={"Authorization": f"Bearer {DUMMY_KEY}"})
            assert ok.status_code == 200 and ok.json()["scheme"] == "https"
        with httpx.Client(trust_env=False, timeout=5) as plain, pytest.raises(httpx.HTTPError):
            plain.get(f"http://127.0.0.1:{port}/health")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert not thread.is_alive()


def api_namespace(key_file: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        service_id="svc",
        bind_host="127.0.0.1",
        port=8123,
        server_backlog=128,
        keep_alive_timeout_seconds=4,
        graceful_shutdown_seconds=12,
        access_log_enabled=False,
        proxy_headers_enabled=False,
        server_header_enabled=False,
        inbound_api_key_file=key_file,
        tls=tls_settings(),
        capability_evidence_path="runs/base.json",
        capability_evidence_sha256="a" * 64,
        concurrency_evidence_path="runs/concurrency.json",
        concurrency_evidence_sha256="b" * 64,
    )


# QA P3-2: generated documentation routes are never served.
DOC_PATHS = ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")
# QA P3-1: raw non-ASCII header bytes (latin-1 and UTF-8) must be a 401, never a 500.
NON_ASCII_AUTHORIZATION = (b"\xe9" + DUMMY_KEY.encode(), "khóa-ключ".encode())


def assert_raw_key_contract(app: Any, path: str, *, health_status: int = 200) -> None:
    with TestClient(app) as client:
        assert client.get("/health").status_code == health_status
        for headers in ({}, {"Authorization": WRONG_KEY}, {"Authorization": f"Bearer {DUMMY_KEY}"}):
            denied = client.get(path, headers=headers)
            assert denied.status_code == 401 and DUMMY_KEY not in denied.text
        for raw in NON_ASCII_AUTHORIZATION:
            denied = client.get(path, headers={"Authorization": raw})  # type: ignore[dict-item]
            assert denied.status_code == 401, denied.text
        assert client.get(path, headers={"Authorization": DUMMY_KEY}).status_code == 200
        for docs in DOC_PATHS:
            assert client.get(docs).status_code == 404
            assert client.get(docs, headers={"Authorization": DUMMY_KEY}).status_code == 404


def test_sam3_serve_wires_the_inbound_key_as_its_authorization_value(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = owned_root(project_tmp)
    key_file = write_secret(root, "sam3.key", DUMMY_KEY.encode())
    service = Sam3ManagedService(
        config(), lambda _slot: FakeAdapter(), provenance=sam_response_provenance()
    )
    resolved = SimpleNamespace(
        managed_paths={"cache_root": root / ".cache", "temp_root": root / ".tmp"},
        project_paths=ProjectPaths(root),
        settings=signal_settings(
            segmentation=SimpleNamespace(
                deployment_mode="managed_local", service=api_namespace(key_file)
            )
        ),
    )
    monkeypatch.setattr(server_module, "sam3_service_from_settings", lambda _resolved: service)
    apps: list[Any] = []
    server_module.serve_sam3_service(resolved, run_server=lambda app, **_kwargs: apps.append(app))
    # The runner closed the service when ``run_server`` returned, so the public /health is the
    # truthful 503 of a closed service (S1), still reachable without the key.
    assert_raw_key_contract(apps[0], "/v1/service-info", health_status=503)


def test_run_composition_requires_loaded_security_and_closes_the_service() -> None:
    """QA P3-8: no plaintext default; a missing security object never reaches a listener."""

    from test_sam3_service import work_item

    from image_correction.concurrency import ServiceBusyError

    with pytest.raises(TypeError):
        server_module.ManagedServiceComposition(  # type: ignore[call-arg]
            app=FastAPI(), service=None, service_id="sam3", api_settings=None
        )
    service = Sam3ManagedService(
        config(), lambda _slot: FakeAdapter(), provenance=sam_response_provenance()
    )
    composition = server_module.ManagedServiceComposition(
        app=FastAPI(),
        service=service,
        service_id="sam3",
        api_settings=SimpleNamespace(),
        security=None,  # type: ignore[arg-type]
    )
    started: list[Any] = []
    with pytest.raises(server_module.ManagedServiceServerError, match="security is not loaded"):
        server_module._run_composition(
            composition, lambda app, **kwargs: started.append((app, kwargs))
        )
    assert started == []
    with pytest.raises(ServiceBusyError, match="closed"):
        service.segment(work_item(1))


def sam_response_provenance() -> Any:
    from test_sam3_service import work_item

    return sam_response(work_item(0)).provenance


def test_editor_serve_wires_the_inbound_key_as_its_authorization_value(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = owned_root(project_tmp)
    key_file = write_secret(root, "editor.key", DUMMY_KEY.encode())
    managed = editor_service(1, tracker())
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpainting",
        service=api_namespace(key_file),
        allow_tf32=False,
    )
    resolved = SimpleNamespace(
        managed_paths={"cache_root": root / ".cache", "temp_root": root / ".tmp"},
        project_paths=ProjectPaths(root),
        settings=signal_settings(editor=SimpleNamespace(local=local)),
    )
    monkeypatch.setattr(server_module, "_load_editor_capabilities", lambda *_args: object())
    monkeypatch.setattr(
        server_module, "editor_service_from_settings", lambda _resolved, **_kwargs: managed
    )
    apps: list[Any] = []
    server_module.serve_editor_service(
        resolved, service_id="svc", run_server=lambda app, **_kwargs: apps.append(app)
    )
    # Closed by the runner on return: the public /health is 503 (S1), reachable without the key.
    assert_raw_key_contract(apps[0], "/v1/service-info", health_status=503)


KNOWLEDGE_PROFILE = "configs/dev.yaml"
EMBEDDING_PROFILE = "configs/services/embedding.example.yaml"


async def never_loaded_embedding(_settings: Any, *, device_id: str) -> Any:
    """Test seam of decision 364(3): composing the curator must not load a model."""

    raise AssertionError(f"no embedding model may load on {device_id}")


def profile_payload(project_root: Path, profile: str) -> dict[str, Any]:
    from image_correction.config import load_runtime_settings

    payload = load_runtime_settings(profile, project_root).settings.model_dump(mode="python")
    if profile == KNOWLEDGE_PROFILE:
        # The injected never-loaded backend factory (decision 364(3) seam) belongs to the managed
        # embedding dev carried before decision 426; the tracked dev profile now binds the
        # external loopback service, whose evidence these key-only tests do not provide.
        swap_in_managed_knowledge_embedding(payload, project_root)
    if profile == EMBEDDING_PROFILE:
        # The example serves HTTPS with service certificates; these tests probe the key only,
        # so the listener is a plain loopback one.
        payload["embedding"]["api"]["bind_host"] = "127.0.0.1"
        payload["embedding"]["api"]["allow_remote_bind"] = False
        payload["embedding"]["api"]["tls"] = {
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        }
    return payload


def keyed_listener(section: dict[str, Any], key_file: str, actor: str | None) -> None:
    section.update(inbound_api_key_file=key_file)
    if actor is not None:
        section.update(
            trusted_gateway_required=True, development_actor_id=None, gateway_actor_id=actor
        )


def assert_bearer_contract(client: TestClient, path: str, health: str = "/health") -> None:
    assert client.get(health).status_code == 200
    for headers in ({}, {"Authorization": f"Bearer {WRONG_KEY}"}, {"Authorization": DUMMY_KEY}):
        denied = client.get(path, headers=headers)
        assert denied.status_code == 401 and DUMMY_KEY not in denied.text
    for raw in NON_ASCII_AUTHORIZATION:
        denied = client.get(path, headers={"Authorization": raw})  # type: ignore[dict-item]
        assert denied.status_code == 401, denied.text
    accepted = client.get(path, headers={"Authorization": f"Bearer {DUMMY_KEY}"})
    assert accepted.status_code == 200, accepted.text
    for docs in DOC_PATHS:
        assert client.get(docs).status_code == 401
        bearer = {"Authorization": f"Bearer {DUMMY_KEY}"}
        assert client.get(docs, headers=bearer).status_code == 404


def test_knowledge_key_maps_to_the_configured_gateway_actor(
    project_root: Path, project_tmp: Path
) -> None:
    root = owned_root(project_tmp)
    key_file = write_secret(root, "knowledge.key", DUMMY_KEY.encode())
    payload = profile_payload(project_root, KNOWLEDGE_PROFILE)
    keyed_listener(payload["knowledge"]["api"], key_file, "knowledge-gateway")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    composition = compose_curator_service(
        resolved, managed_embedding_backend_factory=never_loaded_embedding
    )
    with TestClient(composition.app) as client:
        assert_bearer_contract(client, "/knowledge-v1/dashboard")


def test_knowledge_and_embedding_fail_closed_without_their_key_file(
    project_root: Path, project_tmp: Path
) -> None:
    root = owned_root(project_tmp)
    # The two services are separate profiles (decision 364): each names its own absent file.
    knowledge = profile_payload(project_root, KNOWLEDGE_PROFILE)
    keyed_listener(
        knowledge["knowledge"]["api"], ".secrets/absent-knowledge.key", "knowledge-gateway"
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(knowledge), root)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="key is unavailable"):
        compose_curator_service(resolved, managed_embedding_backend_factory=never_loaded_embedding)
    embedding = profile_payload(project_root, EMBEDDING_PROFILE)
    keyed_listener(embedding["embedding"]["api"], ".secrets/absent-embedding.key", None)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(embedding), root)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="key is unavailable"):
        compose_managed_embedding_service(resolved)


def test_embedding_requires_its_key_and_keeps_health_public(
    project_root: Path, project_tmp: Path
) -> None:
    root = owned_root(project_tmp)
    key_file = write_secret(root, "embedding.key", DUMMY_KEY.encode())
    payload = profile_payload(project_root, EMBEDDING_PROFILE)
    keyed_listener(payload["embedding"]["api"], key_file, None)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    composition = compose_managed_embedding_service(
        resolved, backend_factory=never_loaded_embedding
    )
    # The listener publishes and retracts its lease within one serving lifespan.
    with TestClient(composition.app) as client:
        assert_bearer_contract(client, "/v1/service-info")
        info = client.get(
            "/v1/service-info", headers={"Authorization": f"Bearer {DUMMY_KEY}"}
        ).json()
        denied = client.post(
            "/v1/embeddings",
            json={"input": "x", "model": info["model"]},
            headers={"Authorization": f"Bearer {WRONG_KEY}"},
        )
    assert denied.status_code == 401
    # The example declares ``share: exclusive``, which maps to the dedicated lease.
    assert info["gpu_lease"]["mode"] == "dedicated"


def test_correction_serve_requires_the_key_and_maps_it_to_the_gateway_actor(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = owned_root(project_tmp)
    key_file = write_secret(root, "correction.key", DUMMY_KEY.encode())
    authorize = gateway_key_request_authorizer("correction-gateway")
    # Mirrors the real correction jobs app, which disables its documentation routes.
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @inner.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "live"}

    @inner.get("/v1/correction-jobs/probe")
    async def probe(request: Request) -> dict[str, str]:
        return {"actor": authorize(request)}

    service = api_namespace(key_file)
    service.gateway_actor_id = "correction-gateway"
    service.max_concurrent_jobs = 1
    service.max_queue_jobs = 1
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=signal_settings(correction=SimpleNamespace(service=service)),
    )
    monkeypatch.setattr(
        production_module,
        "correction_production_from_settings",
        lambda *_args, **_kwargs: SimpleNamespace(app=inner),
    )
    apps: list[Any] = []
    production_module.serve_correction_jobs(
        resolved,  # type: ignore[arg-type]
        run_server=lambda app, **_kwargs: apps.append(app),
    )
    with TestClient(apps[0]) as client:
        assert_bearer_contract(client, "/v1/correction-jobs/probe", health="/health/live")
        # Liveness (/health/live and the S1 /health) is public; the keyed /ready is not
        # (``inner`` has no /health route, so the public path reaches a 404, never a 401).
        assert client.get("/health").status_code == 404
        assert client.get("/ready").status_code == 401
        body = client.get(
            "/v1/correction-jobs/probe", headers={"Authorization": f"Bearer {DUMMY_KEY}"}
        ).json()
    assert body == {"actor": "correction-gateway"}
    # Without the middleware the actor is never present, so the authorizer refuses.
    with pytest.raises(PermissionError):
        authorize(SimpleNamespace(scope={"state": {}}))


def test_correction_gateway_actor_replaces_the_injected_authorizer_requirement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ReachedStoreError(Exception):
        pass

    def reached(_resolved: object) -> object:
        raise ReachedStoreError

    monkeypatch.setattr(production_module, "correction_store_from_runtime", reached)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=True, gateway_actor_id="gw"
                ),
                # R2 WP12-A2: the managed-route refusal reads the order before the store.
                candidate_policy=SimpleNamespace(ordered_service_ids=(), route_chain=()),
            )
        )
    )
    with pytest.raises(ReachedStoreError):
        production_module.correction_production_from_settings(resolved)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_knowledge_authorizer_accepts_only_the_configured_actor() -> None:
    authorizer = GatewayKeyActorAuthorizer("knowledge-gateway")
    accepted = await authorizer.authorize(
        SimpleNamespace(state={"gateway_actor_id": "knowledge-gateway"})
    )
    assert accepted is not None and accepted.actor_id == "knowledge-gateway"
    assert await authorizer.authorize(SimpleNamespace(state={})) is None
    assert await authorizer.authorize(SimpleNamespace(state={"gateway_actor_id": "x"})) is None


def test_validate_file_checks_presence_and_size_without_reading(project_tmp: Path) -> None:
    root = owned_root(project_tmp)
    present = write_secret(root, "present.pem", b"x" * 16)
    empty = write_secret(root, "empty.pem", b"")
    loader = SecretLoader(ProjectPaths(root), max_bytes=8)
    from image_correction.secrets import SecretLoadError

    with pytest.raises(SecretLoadError):
        loader.validate_file(present)  # larger than the bound
    with pytest.raises(SecretLoadError):
        loader.validate_file(empty)
    with pytest.raises(SecretLoadError):
        loader.validate_file(".secrets/absent.pem")
    assert SecretLoader(ProjectPaths(root)).validate_file(present) == (root / present).resolve()


HOST_SET = "configs/hosts/gpu-host.example.yaml"
HOST_MEMBERS = {
    "sam3": "configs/services/sam3.example.yaml",
    "editor": "configs/services/editor-sdxl.example.yaml",
    "vlm": "configs/services/vlm.example.yaml",
    "embedding": "configs/services/embedding.example.yaml",
}


def host_root(project_root: Path, project_tmp: Path) -> Path:
    """Copy the tracked host set and its member profiles into a test-owned root."""

    root = project_tmp / "host-root"
    for relative in (HOST_SET, *HOST_MEMBERS.values()):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((project_root / relative).read_bytes())
    return root


def edit_yaml(root: Path, relative: str, change: Any) -> None:
    import yaml

    path = root / relative
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(payload)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def validate_member(root: Path, kind: Any, service_id: str | None = None) -> Any:
    from image_correction.config import load_service_settings
    from image_correction.host_service_set import validate_host_service_set

    resolved = load_service_settings(HOST_MEMBERS[kind], root, kind)
    return validate_host_service_set(resolved, kind, service_id=service_id)


def test_host_set_accepts_the_disjoint_dedicated_example(
    project_root: Path, project_tmp: Path
) -> None:
    root = host_root(project_root, project_tmp)
    claims = validate_member(root, "sam3")
    assert {claim.member.kind for claim in claims} == set(HOST_MEMBERS)
    owned = [gpu for claim in claims for gpu in claim.gpu_ids]
    assert len(owned) == len(set(owned))
    assert validate_member(root, "editor", "sdxl") == claims


def test_host_set_rejects_a_dedicated_gpu_claimed_twice(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.host_service_set import HostServiceSetError

    root = host_root(project_root, project_tmp)
    sam_gpu = validate_member(root, "sam3")[0].gpu_ids

    # B3 moved the editor's GPU choice to ``resources.gpu_ids`` (the old key is refused by name);
    # the per-GPU budget is keyed by the same ids, so it moves with them.
    def move(resources: dict[str, Any]) -> None:
        budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
        resources["gpu_ids"] = sorted(sam_gpu)
        resources["gpu_vram_budget_bytes"] = dict.fromkeys(sorted(sam_gpu), budget)

    def collide(payload: dict[str, Any]) -> None:
        move(payload["editor"]["local"]["resources"])
        move(payload["editor"]["local_services"]["sdxl"]["resources"])

    edit_yaml(root, HOST_MEMBERS["editor"], collide)
    with pytest.raises(HostServiceSetError, match=r"dedicated GPU \d+ is claimed by more"):
        validate_member(root, "sam3")


def test_host_set_rejects_non_members_and_contradictions(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.host_service_set import HostServiceSetError

    root = host_root(project_root, project_tmp)
    edit_yaml(
        root,
        HOST_SET,
        lambda payload: payload.update(
            members=[m for m in payload["members"] if m["kind"] != "vlm"]
        ),
    )
    with pytest.raises(HostServiceSetError, match="not a member"):
        validate_member(root, "vlm")
    edit_yaml(root, HOST_SET, lambda payload: payload.update(lease_directory="./.tmp/other"))
    with pytest.raises(HostServiceSetError, match="lease directory differs"):
        validate_member(root, "sam3")
    (root / HOST_SET).write_text("schema_version: '0.1'\nmembers: []\n", encoding="utf-8")
    with pytest.raises(HostServiceSetError, match=r"schema 0\.1 is replaced by host-resources/1"):
        validate_member(root, "sam3")
    (root / HOST_SET).write_text(
        "schema_version: host-resources/1\nmembers: []\n", encoding="utf-8"
    )
    with pytest.raises(HostServiceSetError, match="is invalid"):
        validate_member(root, "sam3")
    (root / HOST_SET).unlink()
    with pytest.raises(HostServiceSetError, match="unavailable"):
        validate_member(root, "sam3")


def test_host_member_schema_binds_editor_routes_and_profile_paths() -> None:
    from pydantic import ValidationError

    from image_correction.host_service_set import HostServiceMember

    with pytest.raises(ValidationError, match="exactly editor members"):
        HostServiceMember(profile="configs/a.yaml", kind="editor", service_id=None)
    with pytest.raises(ValidationError, match="exactly editor members"):
        HostServiceMember(profile="configs/a.yaml", kind="sam3", service_id="sdxl")
    for profile in ("../configs/a.yaml", "configs/a.json", "/configs/a.yaml", "models/a.yaml"):
        with pytest.raises(ValidationError, match=r"configs/\*\.yaml"):
            HostServiceMember(profile=profile, kind="sam3", service_id=None)


def test_vlm_serve_cli_loads_the_vlm_profile_and_reports_setup_failures(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import image_correction.cli as cli_module
    import image_correction.vlm_gateway as gateway_module
    from image_correction.cli import main

    served: list[Any] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(gateway_module, "serve_vlm_gateway", served.append)
    argv = ["vlm-serve", "--project-root", str(project_root), "--config", HOST_MEMBERS["vlm"]]
    assert main(argv) == 0
    assert served[0].settings.service_profile == "vlm"
    wrong = ["vlm-serve", "--project-root", str(project_root), "--config", HOST_MEMBERS["sam3"]]
    assert main(wrong) == 2
    assert '"reason": "vlm_service_setup"' in capsys.readouterr().out
