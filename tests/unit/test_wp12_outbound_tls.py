"""R2 WP12-A1 QA P1-1: outbound clients trust a configured private CA, and only it.

A real loopback uvicorn TLS listener serves a certificate issued by test CA "A". Each
production transport configured with CA A completes the request; the same transport
configured with an unrelated CA "B" fails the TLS handshake. All material is generated
per test under a test-owned root in ``.tmp``.
"""

from __future__ import annotations

import copy
import os
import re
import ssl
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest
from pydantic import ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from wp12_tls_material import (
    issue_loopback_leaf,
    loopback_server,
    new_authority,
    pem_certificate,
    pem_key,
    write_owned,
)

from image_correction import editor_client as editor_client_module
from image_correction import openai_embeddings as embeddings_module
from image_correction import openai_images_editor as images_module
from image_correction import qwen_client as qwen_module
from image_correction import sam3_client as sam3_client_module
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.editor_client import EditorClientError
from image_correction.openai_embeddings import OpenAIEmbeddingConfig
from image_correction.outbound_tls import (
    MAX_CA_BUNDLE_BYTES,
    OutboundTlsError,
    client_verify,
    require_https_for_bundle,
    resolve_ca_bundle,
    validate_ca_bundle_setting,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import qwen_client_config_from_settings
from image_correction.sam3_client import Sam3ClientError, sam3_client_config_from_settings
from tests.config_factories import TestQwenClientConfig as QwenConfigForTest

CORRECTION_EXAMPLE = "configs/services/correction.example.yaml"
EMBEDDING_RESPONSE = {
    "object": "list",
    "data": [{"object": "embedding", "index": 0, "embedding": [1.0, 2.0, 3.0]}],
    "model": "reviewed-embedding-model",
    "usage": {"prompt_tokens": 1, "total_tokens": 1},
}
COMPLETION_RESPONSE = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "created": 0,
    "model": "qwen-local",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "{}"},
            "finish_reason": "stop",
        }
    ],
}
IMAGES_RESPONSE = {"created": 0, "data": [{"b64_json": "dGVzdC1vd25lZA=="}]}
DUMMY_KEY = "test-owned-dummy-openai-key-00000000"


class TlsWorld:
    """Two unrelated CAs and a loopback server certificate issued by CA A."""

    def __init__(self, root: Path) -> None:
        self.root = root
        authority_a = new_authority("wp12 test CA A")
        authority_b = new_authority("wp12 test CA B")
        leaf, key = issue_loopback_leaf(authority_a)
        self.ca_a = write_owned(root, "tls/ca-a.pem", pem_certificate(authority_a))
        self.ca_b = write_owned(root, "tls/ca-b.pem", pem_certificate(authority_b))
        self.server_certificate = str(root / write_owned(root, "srv/leaf.crt", leaf))
        self.server_key = str(root / write_owned(root, "srv/leaf.key", pem_key(key)))
        self.paths = ProjectPaths(root)

    def bundle(self, name: str) -> Path:
        resolved = resolve_ca_bundle(self.paths, name)
        assert resolved is not None
        return resolved

    def server(self) -> Any:
        return loopback_server(
            _app(), ssl_certfile=self.server_certificate, ssl_keyfile=self.server_key
        )


@pytest.fixture
def world(project_tmp: Path) -> TlsWorld:
    return TlsWorld(project_tmp / "owned-root")


def _app() -> Any:
    from starlette.applications import Starlette

    async def multipart(request: Request) -> Response:
        await request.body()
        return Response(b"accepted", media_type="text/plain")

    async def embeddings(request: Request) -> Response:
        await request.body()
        return JSONResponse(EMBEDDING_RESPONSE)

    async def completions(request: Request) -> Response:
        await request.body()
        return JSONResponse(COMPLETION_RESPONSE)

    async def image_edits(request: Request) -> Response:
        await request.body()
        return JSONResponse(IMAGES_RESPONSE)

    return Starlette(
        routes=[
            Route("/v1/upload", multipart, methods=["POST"]),
            Route("/v1/embeddings", embeddings, methods=["POST"]),
            Route("/v1/chat/completions", completions, methods=["POST"]),
            Route("/v1/images/edits", image_edits, methods=["POST"]),
        ]
    )


FILES = [("image", ("source.png", b"\x89PNG\r\n\x1a\n", "image/png"))]


def _multipart_post(transport: Any, url: str) -> Any:
    try:
        return transport.post(
            url=f"{url}/v1/upload",
            headers={},
            files=FILES,
            timeout_seconds=5.0,
            max_response_bytes=1_024,
        )
    finally:
        transport.close()


def test_sam_and_editor_transports_trust_only_the_configured_ca(world: TlsWorld) -> None:
    with world.server() as url:
        for module in (sam3_client_module, editor_client_module):
            accepted = _multipart_post(
                module._HttpxMultipartTransport(world.bundle(world.ca_a)), url
            )
            assert accepted.status_code == 200 and accepted.body == b"accepted"
        with pytest.raises(Sam3ClientError) as sam_failure:
            _multipart_post(
                sam3_client_module._HttpxMultipartTransport(world.bundle(world.ca_b)), url
            )
        with pytest.raises(EditorClientError) as editor_failure:
            _multipart_post(
                editor_client_module._HttpxMultipartTransport(world.bundle(world.ca_b)), url
            )
        # The default public store does not trust the private CA either.
        with pytest.raises(Sam3ClientError):
            _multipart_post(sam3_client_module._HttpxMultipartTransport(None), url)
    assert sam_failure.value.code == "transport_failed"
    assert editor_failure.value.code == "transport_failed"
    for failure in (sam_failure.value, editor_failure.value):
        assert isinstance(failure.__cause__, httpx.ConnectError)
        assert "CERTIFICATE_VERIFY_FAILED" in str(failure.__cause__)


def _embedding_config(bundle: Path, url: str) -> OpenAIEmbeddingConfig:
    return OpenAIEmbeddingConfig.model_validate(
        {
            "protocol": "openai_embeddings",
            "protocol_revision": "openai-3.13.0",
            "endpoint_route": "/embeddings",
            "base_url": f"{url}/v1",
            "model": "reviewed-embedding-model",
            "dimensions": 3,
            "encoding_format": "float",
            "max_batch_size": 4,
            "max_concurrent_requests": 2,
            "request_timeout_seconds": 5.0,
            "max_input_characters": 64,
            "max_response_bytes": 4_096,
            "transport_retries": 0,
            "backend_extension_policy": "forbid",
            "tls_ca_bundle": bundle,
        }
    )


def _embed(bundle: Path, url: str) -> Any:
    transport = embeddings_module._OfficialEmbeddingTransport(
        _embedding_config(bundle, url), lambda: "test-owned-dummy-embedding-key-0000"
    )
    try:
        return transport.create_embeddings(
            input_texts=["probe"],
            model="reviewed-embedding-model",
            dimensions=3,
            encoding_format="float",
            timeout_seconds=5.0,
        )
    finally:
        transport.close()


def _complete(bundle: Path, url: str) -> Any:
    config = QwenConfigForTest(
        base_url=f"{url}/v1", expected_model="qwen-local", tls_ca_bundle=bundle
    )
    transport = qwen_module._OfficialOpenAITransport(config, None)
    try:
        return transport.create_completion(
            messages=[{"role": "user", "content": "probe"}],
            model="qwen-local",
            timeout_seconds=5.0,
            max_output_tokens=config.max_output_tokens,
            response_schema={"type": "object"},
        )
    finally:
        transport.close()


def test_openai_sdk_transports_trust_only_the_configured_ca(world: TlsWorld) -> None:
    with world.server() as url:
        assert _embed(world.bundle(world.ca_a), url).data[0].embedding == [1.0, 2.0, 3.0]
        assert _complete(world.bundle(world.ca_a), url).choices[0].message.content == "{}"
        with pytest.raises(openai.APIConnectionError) as embedding_failure:
            _embed(world.bundle(world.ca_b), url)
        with pytest.raises(openai.APIConnectionError) as completion_failure:
            _complete(world.bundle(world.ca_b), url)
    for failure in (embedding_failure.value, completion_failure.value):
        assert "CERTIFICATE_VERIFY_FAILED" in repr(failure.__cause__)


def _ca_subjects(client: httpx.Client | httpx.AsyncClient) -> set[str]:
    context = client._transport._pool._ssl_context  # type: ignore[attr-defined]
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    return {
        value
        for certificate in context.get_ca_certs()
        for rdn in certificate["subject"]
        for key, value in rdn
        if key == "commonName"
    }


def test_every_async_and_images_transport_loads_the_configured_ca(world: TlsWorld) -> None:
    """Async and Images Edit transports build their httpx pool from the same context."""

    import asyncio

    from test_openai_images_editor import config as images_config

    bundle = world.bundle(world.ca_a)
    key = "test-owned-dummy-openai-key-00000000"
    images_sync = images_module._OfficialImagesEditTransport(
        images_config(tls_ca_bundle=bundle), lambda: key
    )
    images_async = images_module._OfficialAsyncImagesEditTransport(
        images_config(tls_ca_bundle=bundle), lambda: key
    )
    embed_async = embeddings_module._OfficialAsyncEmbeddingTransport(
        _embedding_config(bundle, "https://127.0.0.1:9"), lambda: key
    )
    qwen_async = qwen_module._OfficialAsyncOpenAITransport(
        QwenConfigForTest(
            base_url="https://127.0.0.1:9/v1", expected_model="qwen-local", tls_ca_bundle=bundle
        ),
        None,
    )
    try:
        for transport in (images_sync, images_async, embed_async, qwen_async):
            assert "wp12 test CA A" in _ca_subjects(transport._client._client)
    finally:
        images_sync.close()

        async def close_async() -> None:
            await images_async.close()
            await embed_async.close()
            await qwen_async.close()

        asyncio.run(close_async())


EDIT_ARGUMENTS: dict[str, Any] = {
    "images": [("source.png", b"\x89PNG\r\n\x1a\n", "image/png")],
    "prompt": "probe",
    "mask": None,
    "model": "reviewed-image-edit-model",
    "output_format": "png",
    "size": "1024x1024",
    "timeout_seconds": 5.0,
    "extension_fields": {},
}


def _images_config(bundle: Path, url: str) -> Any:
    from test_openai_images_editor import config as images_config
    from test_openai_images_editor import evidence as images_evidence

    base_url = f"{url}/v1"
    return images_config(
        tls_ca_bundle=bundle,
        base_url=base_url,
        capability_evidence=images_evidence(base_url=base_url),
    )


def _edit_sync(bundle: Path, url: str) -> Any:
    transport = images_module._OfficialImagesEditTransport(
        _images_config(bundle, url), lambda: DUMMY_KEY
    )
    try:
        return transport.edit_image(**EDIT_ARGUMENTS)
    finally:
        transport.close()


async def _edit_async(bundle: Path, url: str) -> Any:
    transport = images_module._OfficialAsyncImagesEditTransport(
        _images_config(bundle, url), lambda: DUMMY_KEY
    )
    try:
        return await transport.edit_image(**EDIT_ARGUMENTS)
    finally:
        await transport.close()


async def _embed_async(bundle: Path, url: str) -> Any:
    transport = embeddings_module._OfficialAsyncEmbeddingTransport(
        _embedding_config(bundle, url), lambda: DUMMY_KEY
    )
    try:
        return await transport.create_embeddings(
            input_texts=["probe"],
            model="reviewed-embedding-model",
            dimensions=3,
            encoding_format="float",
            timeout_seconds=5.0,
        )
    finally:
        await transport.close()


async def _complete_async(bundle: Path, url: str) -> Any:
    config = QwenConfigForTest(
        base_url=f"{url}/v1", expected_model="qwen-local", tls_ca_bundle=bundle
    )
    transport = qwen_module._OfficialAsyncOpenAITransport(config, None)
    try:
        return await transport.create_completion(
            messages=[{"role": "user", "content": "probe"}],
            model="qwen-local",
            timeout_seconds=5.0,
            max_output_tokens=config.max_output_tokens,
            response_schema={"type": "object"},
        )
    finally:
        await transport.close()


def test_async_and_images_transports_fail_a_real_handshake_with_another_ca(
    world: TlsWorld,
) -> None:
    """QA round 2 item 7: a real TLS handshake, not only the loaded CA subjects.

    Each async and Images Edit transport completes a request against the CA A listener
    with the CA A bundle and fails certificate verification with the CA B bundle.
    """

    import asyncio

    calls: dict[str, Any] = {
        "images_sync": _edit_sync,
        "images_async": lambda bundle, url: asyncio.run(_edit_async(bundle, url)),
        "embeddings_async": lambda bundle, url: asyncio.run(_embed_async(bundle, url)),
        "qwen_async": lambda bundle, url: asyncio.run(_complete_async(bundle, url)),
    }
    failures: dict[str, BaseException] = {}
    with world.server() as url:
        accepted = {name: call(world.bundle(world.ca_a), url) for name, call in calls.items()}
        for name, call in calls.items():
            with pytest.raises(openai.APIConnectionError) as failure:
                call(world.bundle(world.ca_b), url)
            failures[name] = failure.value
    assert accepted["images_sync"].data[0].b64_json == IMAGES_RESPONSE["data"][0]["b64_json"]
    assert accepted["images_async"].data[0].b64_json == IMAGES_RESPONSE["data"][0]["b64_json"]
    assert accepted["embeddings_async"].data[0].embedding == [1.0, 2.0, 3.0]
    assert accepted["qwen_async"].choices[0].message.content == "{}"
    for name, error in failures.items():
        assert "CERTIFICATE_VERIFY_FAILED" in repr(error.__cause__), name


@pytest.mark.parametrize(
    ("value", "base_url", "message"),
    [
        (None, "https://127.0.0.1:8443/v1", "loopback HTTPS endpoint requires"),
        (None, "https://localhost:8443/v1", "loopback HTTPS endpoint requires"),
        ("./tls/ca.pem", "http://127.0.0.1:8080/v1", "valid only for an HTTPS endpoint"),
        ("./tls/ca.pem", None, "valid only for an HTTPS endpoint"),
        ("/etc/ssl/ca.pem", "https://svc.example/v1", "project-relative PEM"),
        ("C:/tls/ca.pem", "https://svc.example/v1", "project-relative PEM"),
        ("tls/../ca.pem", "https://svc.example/v1", "project-relative PEM"),
        ("tls/ca.txt", "https://svc.example/v1", "project-relative PEM"),
        ("", "https://svc.example/v1", "project-relative PEM"),
        (".secrets/ca.pem", "https://svc.example/v1", "must not be under .secrets"),
        ("./.secrets/ca.crt", "https://svc.example/v1", "must not be under .secrets"),
        (".Secrets/x.pem", "https://svc.example/v1", "must not be under .secrets"),
        ("./.SECRETS/ca.crt", "https://svc.example/v1", "must not be under .secrets"),
    ],
)
def test_ca_bundle_setting_rejects_unsafe_shapes(
    value: str | None, base_url: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        validate_ca_bundle_setting(value, base_url=base_url, label="probe")


@pytest.mark.parametrize(
    ("value", "base_url"),
    [
        (None, "http://127.0.0.1:8080/v1"),
        (None, None),
        (None, "https://svc.example/v1"),
        ("./tls/internal-ca.pem", "https://svc.example/v1"),
        ("tls/nested/ca.crt", "https://127.0.0.1:8443/v1"),
    ],
)
def test_ca_bundle_setting_accepts_valid_shapes(value: str | None, base_url: str | None) -> None:
    validate_ca_bundle_setting(value, base_url=base_url, label="probe")


def _directory_link(link: Path, target: Path) -> None:
    """A junction on Windows (no privilege needed) or a symlink elsewhere."""

    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_resolution_refuses_bundles_that_resolve_into_secrets(world: TlsWorld) -> None:
    """QA round 2 item 1: the credential root is refused by spelling and after resolution."""

    # A test-owned stand-in for the credential root, inside the test-owned project root.
    write_owned(world.root, ".secrets/ca-in-secrets.pem", pem_certificate(new_authority("s")))
    for name in (".secrets/ca-in-secrets.pem", ".Secrets/ca-in-secrets.pem"):
        if not (world.root / name).exists():
            continue  # a case-sensitive filesystem has no ``.Secrets`` directory
        with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            resolve_ca_bundle(world.paths, name)
    try:
        _directory_link(world.root / "tls-link", world.root / ".secrets")
    except OSError as error:
        pytest.skip(f"directory links are unavailable on this host: {error}")
    validate_ca_bundle_setting(
        "./tls-link/ca-in-secrets.pem", base_url="https://svc.example/v1", label="probe"
    )  # the spelling alone looks harmless
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        resolve_ca_bundle(world.paths, "tls-link/ca-in-secrets.pem")
    try:
        os.symlink(world.root / ".secrets" / "ca-in-secrets.pem", world.root / "tls" / "l.pem")
    except OSError:
        return  # file symlinks need a privilege on Windows; the junction case covered it
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        resolve_ca_bundle(world.paths, "tls/l.pem")


def test_resolution_rejects_missing_empty_oversized_garbage_and_escaping_bundles(
    world: TlsWorld,
) -> None:
    assert resolve_ca_bundle(world.paths, None) is None
    assert client_verify(None) is True
    write_owned(world.root, "tls/empty.pem", b"")
    write_owned(world.root, "tls/garbage.pem", b"not a certificate")
    write_owned(world.root, "tls/huge.pem", b"x" * (MAX_CA_BUNDLE_BYTES + 1))
    (world.root / "tls" / "folder.pem").mkdir()
    for name in ("tls/absent.pem", "tls/empty.pem", "tls/huge.pem", "tls/folder.pem"):
        with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            resolve_ca_bundle(world.paths, name)
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is invalid$"):
        resolve_ca_bundle(world.paths, "tls/garbage.pem")
    outside = world.root.parent / "outside-ca.pem"
    outside.write_bytes(pem_certificate(new_authority("outside")))
    with pytest.raises(OutboundTlsError, match="unavailable"):
        resolve_ca_bundle(world.paths, "../outside-ca.pem")
    context = client_verify(world.bundle(world.ca_a))
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    with pytest.raises(ValueError, match="resolved absolute path"):
        require_https_for_bundle(Path("tls/ca-a.pem"), "https://svc.example/v1", "probe")
    with pytest.raises(ValueError, match="requires an HTTPS endpoint"):
        require_https_for_bundle(world.bundle(world.ca_a), "http://127.0.0.1:1/v1", "probe")


def _correction_payload(project_root: Path) -> dict[str, Any]:
    return load_runtime_settings(CORRECTION_EXAMPLE, project_root).settings.model_dump(
        mode="python"
    )


def test_profiles_validate_and_override_every_binding(project_root: Path) -> None:
    payload = _correction_payload(project_root)
    overridden = copy.deepcopy(payload)
    overridden["vision"]["tls_ca_bundle_file"] = "./tls/vision-override.pem"
    overridden["segmentation"]["tls_ca_bundle_file"] = None
    settings = RuntimeSettings.model_validate(overridden)
    assert settings.require_vision().tls_ca_bundle_file == "./tls/vision-override.pem"
    assert settings.segmentation is not None
    assert settings.segmentation.tls_ca_bundle_file is None
    for section in ("vision", "segmentation"):
        broken = copy.deepcopy(payload)
        broken[section]["tls_ca_bundle_file"] = ".secrets/ca.pem"
        with pytest.raises(ValidationError, match=r"must not be under \.secrets"):
            RuntimeSettings.model_validate(broken)
        missing = copy.deepcopy(payload)
        del missing[section]["tls_ca_bundle_file"]
        # Omission is a setup error: every binding declares the field explicitly.
        with pytest.raises(ValidationError, match=r"every setting explicitly|tls_ca_bundle_file"):
            RuntimeSettings.model_validate(missing)
    loopback = copy.deepcopy(payload)
    loopback["segmentation"]["endpoints"] = [{"url": "https://127.0.0.1:8443/v1"}]
    loopback["segmentation"]["tls_ca_bundle_file"] = None
    with pytest.raises(ValidationError, match="loopback HTTPS endpoint requires"):
        RuntimeSettings.model_validate(loopback)


def test_client_factories_resolve_the_bundle_inside_their_project_root(
    project_root: Path, world: TlsWorld
) -> None:
    payload = _correction_payload(project_root)
    payload["vision"]["tls_ca_bundle_file"] = world.ca_a
    payload["segmentation"]["tls_ca_bundle_file"] = world.ca_a
    settings = RuntimeSettings.model_validate(payload)
    # Role resolution needs a real resolved object (it snapshots the source config).
    resolved = replace(
        load_runtime_settings(CORRECTION_EXAMPLE, project_root),
        settings=settings,
        project_paths=world.paths,
    )
    sam = sam3_client_config_from_settings(resolved, authorization_value="Bearer dummy")
    assert sam.tls_ca_bundle == (world.root / world.ca_a).resolve()
    assert "custom_ca=True" in repr(sam)
    vision = qwen_client_config_from_settings(resolved, stage="base")
    assert vision.tls_ca_bundle == (world.root / world.ca_a).resolve()
    # A managed replica override is loopback HTTP and never inherits the bundle.
    replica = qwen_client_config_from_settings(
        resolved,
        stage="base",
        base_url="http://127.0.0.1:8080/v1",
    )
    assert replica.tls_ca_bundle is None
    payload["segmentation"]["tls_ca_bundle_file"] = "./tls/absent.pem"
    absent = SimpleNamespace(
        settings=RuntimeSettings.model_validate(payload), project_paths=world.paths
    )
    with pytest.raises(OutboundTlsError, match="unavailable"):
        sam3_client_config_from_settings(absent, authorization_value="Bearer dummy")


def test_source_never_disables_certificate_verification(project_root: Path) -> None:
    pattern = re.compile(r"verify\s*=\s*False|CERT_NONE|check_hostname\s*=\s*False")
    offenders = [
        path.relative_to(project_root).as_posix()
        for path in sorted((project_root / "src").rglob("*.py"))
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
