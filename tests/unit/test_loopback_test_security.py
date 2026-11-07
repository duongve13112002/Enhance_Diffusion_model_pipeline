"""B3 temporary service credentials use a separate, explicit loopback context."""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import os
import ssl
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from wp12_tls_material import (
    loopback_server,
    new_authority,
    pem_certificate,
    pem_key,
    self_signed_pair,
    write_owned,
)

from image_correction.config import (
    ConfigurationError,
    LoopbackTestSecuritySettings,
    RuntimeSettings,
    project_service_secret_loader,
    resolve_runtime_settings,
)
from image_correction.endpoint_settings import set_section_url
from image_correction.secrets import SecretLoadError
from image_correction.service_boundary import load_inbound_security, wrap_inbound_app
from tests.support.qualification import TEST_QUALIFICATION

PROFILES = {
    "vlm": "vlm.example.yaml",
    "sam3": "sam3.example.yaml",
    "editor": "editor-sdxl.example.yaml",
    "embedding": "embedding.example.yaml",
    "knowledge": "knowledge.example.yaml",
    "correction": "correction.example.yaml",
}
KEY = "A" * 40
OTHER_KEY = "B" * 40


def _profile(kind: str, run_id: str = "b3-one") -> dict:
    path = Path(__file__).resolve().parents[2] / "configs" / "services" / PROFILES[kind]
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["loopback_test_security"] = {
        "mode": "temporary_credentials_v1",
        "credential_project_root": f".tmp/{run_id}",
    }
    if raw.get("model_setup") is not None:
        raw["model_setup"]["hf_token_file"] = None
    if kind == "vlm":
        listener = raw["vision"]["service"]
    elif kind == "sam3":
        listener = raw["segmentation"]["service"]
    elif kind == "editor":
        listener = raw["editor"]["local"]["service"]
    elif kind == "embedding":
        listener = raw["embedding"]["api"]
    elif kind == "knowledge":
        listener = raw["knowledge"]["api"]
    else:
        listener = raw["correction"]["service"]
        for binding in (raw["vision"], raw["segmentation"]):
            set_section_url(binding, "https://127.0.0.1:8443/v1")
        for binding in raw["editor"]["openai_images_routes"].values():
            binding["base_url"] = "https://127.0.0.1:8443/v1"
    if kind == "knowledge":
        set_section_url(raw["knowledge"]["embedding"], "https://127.0.0.1:8443/v1")
    listener["bind_host"] = "127.0.0.1"
    listener["allow_remote_bind"] = False
    listener["proxy_headers_enabled"] = False
    listener["inbound_api_key_file"] = ".secrets/service.key"
    listener["tls"] = {
        "mode": "service",
        "certificate_file": ".secrets/tls.crt",
        "private_key_file": ".secrets/tls.key",
        "trusted_proxy_addresses": [],
    }
    if kind == "editor":
        raw["editor"]["local_services"]["sdxl"]["service"] = dict(listener)
    return raw


def _root(tmp_path: Path, run_id: str) -> Path:
    root = tmp_path / ".tmp" / run_id
    (root / ".secrets").mkdir(parents=True)
    return root


def _write_key(root: Path, value: str) -> None:
    path = root / ".secrets" / "service.key"
    path.write_text(value, encoding="utf-8")
    if os.name == "posix":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


@pytest.mark.parametrize("kind", PROFILES)
def test_all_standalone_profiles_resolve_the_scoped_key_without_canonical_fallback(
    tmp_path: Path, kind: str
) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    settings = RuntimeSettings.model_validate(_profile(kind))
    resolved = resolve_runtime_settings(settings, tmp_path)
    assert resolved.service_credential_root == scoped
    assert project_service_secret_loader(resolved).load(".secrets/service.key").value == KEY
    assert resolved.project_paths.root == tmp_path
    assert resolved.managed_paths["cache_root"] == tmp_path / ".cache"
    (scoped / ".secrets" / "service.key").unlink()
    with pytest.raises(SecretLoadError):
        project_service_secret_loader(resolved).load(".secrets/service.key")


def test_two_contexts_with_equal_logical_names_remain_isolated(tmp_path: Path) -> None:
    first = _root(tmp_path, "b3-one")
    second = _root(tmp_path, "b3-two")
    _write_key(first, KEY)
    _write_key(second, OTHER_KEY)
    one = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("vlm", "b3-one")), tmp_path
    )
    two = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("vlm", "b3-two")), tmp_path
    )
    assert project_service_secret_loader(one).load(".secrets/service.key").value == KEY
    assert project_service_secret_loader(two).load(".secrets/service.key").value == OTHER_KEY
    with pytest.raises(ConfigurationError, match="context"):
        project_service_secret_loader(
            type(one)(
                one.settings,
                one.project_paths,
                one.managed_paths,
                one.credential_paths,
                one.component_paths,
                one.config_path,
                two.service_credential_root,
            )
        )


def test_two_loopback_listeners_keep_dummy_keys_isolated_during_overlap(tmp_path: Path) -> None:
    first = _root(tmp_path, "b3-one")
    second = _root(tmp_path, "b3-two")
    _write_key(first, KEY)
    _write_key(second, OTHER_KEY)
    self_signed_pair(first, "tls")
    self_signed_pair(second, "tls")
    one = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("vlm", "b3-one")), tmp_path
    )
    two = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("vlm", "b3-two")), tmp_path
    )
    securities = [
        load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=resolved.settings.vision.service.inbound_api_key_file,
            tls=resolved.settings.vision.service.tls,
            credential_context=resolved,
        )
        for resolved in (one, two)
    ]
    app = FastAPI()

    @app.get("/private")
    def private() -> dict[str, bool]:
        return {"ok": True}

    with (
        loopback_server(
            wrap_inbound_app(app, securities[0], bearer=True), **securities[0].uvicorn_kwargs()
        ) as first_url,
        loopback_server(
            wrap_inbound_app(app, securities[1], bearer=True), **securities[1].uvicorn_kwargs()
        ) as second_url,
    ):

        def call(index: int, key: str) -> int:
            trust = ssl.create_default_context(cafile=str(securities[index].certificate_file))
            with httpx.Client(verify=trust, trust_env=False, timeout=5) as client:
                return client.get(
                    f"{(first_url, second_url)[index]}/private",
                    headers={"Authorization": f"Bearer {key}"},
                ).status_code

        with ThreadPoolExecutor(max_workers=4) as workers:
            outcomes = list(
                workers.map(
                    lambda item: call(*item), [(0, KEY), (1, OTHER_KEY), (0, OTHER_KEY), (1, KEY)]
                )
            )
        assert outcomes == [200, 200, 401, 401]


@pytest.mark.parametrize(
    "bad",
    [
        ".tmp/../b3-one",
        ".tmp//b3-one",
        "./.tmp/b3-one",
        ".TMP/b3-one",
        r".tmp\b3-one",
        r"C:\tmp\b3-one",
        r"\\host\share\b3-one",
        ".secrets/b3-one",
    ],
)
def test_temporary_root_rejects_aliases_and_windows_forms(tmp_path: Path, bad: str) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("vlm")
    raw["loopback_test_security"]["credential_project_root"] = bad
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


@pytest.mark.parametrize(
    "change", ["remote_bind", "plaintext", "missing_key", "proxy", "cloud", "hf", "download"]
)
def test_loopback_mode_fails_closed_before_credential_loading(tmp_path: Path, change: str) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("vlm")
    listener = raw["vision"]["service"]
    if change == "remote_bind":
        listener["bind_host"] = "0.0.0.0"
        listener["allow_remote_bind"] = True
    elif change == "plaintext":
        listener["tls"] = {
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        }
    elif change == "missing_key":
        listener["inbound_api_key_file"] = None
    elif change == "proxy":
        listener["tls"] = {
            "mode": "proxy",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": ["127.0.0.1"],
        }
        listener["proxy_headers_enabled"] = True
    elif change == "cloud":
        raw["policy"] = {"allow_cloud": True}
    elif change == "hf":
        raw["model_setup"]["hf_token_file"] = ".secrets/huggingface.token"
    else:
        raw["model_setup"]["download_missing"] = True
        raw["model_setup"]["allow_network"] = True
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


def test_missing_run_root_and_constructed_mode_are_refused(tmp_path: Path) -> None:
    raw = _profile("vlm")
    settings = RuntimeSettings.model_validate(raw)
    with pytest.raises(ConfigurationError):
        resolve_runtime_settings(settings, tmp_path)
    root = _root(tmp_path, "b3-one")
    _write_key(root, KEY)
    resolved = resolve_runtime_settings(settings, tmp_path)
    altered = settings.model_copy(
        update={
            "loopback_test_security": LoopbackTestSecuritySettings.model_construct(
                mode="wrong", credential_project_root=".tmp/b3-one"
            )
        }
    )
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(altered, tmp_path)
    with pytest.raises(ConfigurationError, match="context"):
        project_service_secret_loader(
            type(resolved)(
                resolved.settings,
                resolved.project_paths,
                resolved.managed_paths,
                resolved.credential_paths,
                resolved.component_paths,
            )
        )


def test_nested_constructed_cloud_and_listener_changes_are_revalidated(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    settings = RuntimeSettings.model_validate(_profile("vlm"))
    cloud = settings.model_copy(
        update={"policy": settings.policy.model_copy(update={"allow_cloud": True})}
    )
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(cloud, tmp_path)
    assert settings.vision is not None and settings.vision.service is not None
    listener = settings.vision.service.model_copy(
        update={"bind_host": "0.0.0.0", "allow_remote_bind": True}
    )
    remote = settings.model_copy(
        update={"vision": settings.vision.model_copy(update={"service": listener})}
    )
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(remote, tmp_path)


def test_normal_profile_keeps_the_canonical_secret_root(tmp_path: Path) -> None:
    raw = _profile("vlm")
    raw.pop("loopback_test_security")
    raw["model_setup"]["hf_token_file"] = ".secrets/huggingface.token"
    settings = RuntimeSettings.model_validate(raw)
    resolved = resolve_runtime_settings(settings, tmp_path)
    assert resolved.service_credential_root is None
    assert project_service_secret_loader(resolved).paths.root == tmp_path


def test_nullable_hf_token_requires_explicit_path_before_authenticated_bootstrap() -> None:
    from image_correction.cli import _require_hf_token_path
    from image_correction.config import ModelSetupSettings

    setup = ModelSetupSettings(
        download_missing=False,
        allow_network=False,
        hf_token_file=None,
        bootstrap_stale_lock_seconds=3600.0,
        bootstrap_lock_timeout_seconds=30.0,
        bootstrap_lock_poll_seconds=0.1,
        bootstrap_max_extracted_bytes=4294967296,
        release_download_timeout_seconds=600.0,
    )
    _require_hf_token_path(setup, False)
    with pytest.raises(ConfigurationError, match="token path"):
        _require_hf_token_path(setup, True)
    normal = setup.model_copy(update={"hf_token_file": ".secrets/huggingface.token"})
    _require_hf_token_path(normal, True)


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://remote.example:8443/v1",
        "https://localhost:8443/v1",
        "http://127.0.0.1:8443/v1",
        "https://0.0.0.0:8443/v1",
    ],
)
def test_correction_rejects_non_loopback_or_plaintext_downstream(
    tmp_path: Path, bad_url: str
) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("correction")
    set_section_url(raw["vision"], bad_url)
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


@pytest.mark.parametrize("field", ["service_api_key_file", "tls_ca_bundle_file"])
def test_correction_requires_downstream_key_and_ca(tmp_path: Path, field: str) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("correction")
    raw["vision"][field] = None
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


def test_mode_requires_standalone_and_rejects_unknown_fields(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("vlm")
    raw["service_profile"] = None
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)
    raw = _profile("vlm")
    raw["loopback_test_security"]["unexpected"] = "yes"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)
    raw = _profile("vlm")
    raw["loopback_test_security"]["mode"] = "temporary_credentials_v2"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


def test_run_root_symlink_is_refused_when_supported(tmp_path: Path) -> None:
    target = _root(tmp_path, "b3-two")
    alias = tmp_path / ".tmp" / "b3-one"
    try:
        alias.symlink_to(target, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"directory symlink unavailable: {error}")
    with pytest.raises(ConfigurationError):
        resolve_runtime_settings(RuntimeSettings.model_validate(_profile("vlm")), tmp_path)


def test_correction_outbound_factories_use_only_scoped_dummy_keys(tmp_path: Path) -> None:
    from image_correction.correction_production import _authorization_value, _sam_client
    from image_correction.external_openai_services import openai_images_credential_provider
    from image_correction.qwen_client import (
        async_qwen_client_from_settings,
        qwen_client_from_settings,
    )

    scoped = _root(tmp_path, "b3-one")
    canonical = tmp_path / ".secrets"
    canonical.mkdir()
    for filename in ("qwen-service.api-key", "sam3-service.api-key", "editor-service.api-key"):
        for root, value in ((scoped, KEY), (tmp_path, OTHER_KEY)):
            path = root / ".secrets" / filename
            path.write_text(value, encoding="utf-8")
            if os.name == "posix":
                path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    authority_cert, _ = self_signed_pair(scoped, "tls")
    public_ca = tmp_path / "tls" / "internal-ca.pem"
    public_ca.parent.mkdir()
    public_ca.write_bytes((scoped / authority_cert).read_bytes())
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("correction")), tmp_path
    )
    assert _authorization_value(resolved, ".secrets/sam3-service.api-key") == KEY
    binding = resolved.settings.editor.openai_images_routes["editor-images-edit"]
    assert openai_images_credential_provider(resolved, binding)() == KEY
    sam = _sam_client(resolved)
    assert sam.config.authorization_value == KEY
    sam.close()
    qwen = qwen_client_from_settings(resolved, stage="base")
    qwen.close()
    async_qwen = async_qwen_client_from_settings(resolved, stage="base")
    asyncio.run(async_qwen.close())
    assert resolved.credential_paths["qwen_service"].is_relative_to(scoped)
    assert resolved.credential_paths["sam3_service"].is_relative_to(scoped)
    assert resolved.credential_paths["openai_images_route:editor-images-edit"].is_relative_to(
        scoped
    )


def test_knowledge_external_embedding_uses_scoped_credential_path(tmp_path: Path) -> None:
    from image_correction.config import RuntimeServiceSecretLoader
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings

    scoped = _root(tmp_path, "b3-one")
    path = scoped / ".secrets" / "embedding-service.api-key"
    path.write_text(KEY, encoding="utf-8")
    if os.name == "posix":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    certificate, _ = self_signed_pair(scoped, "tls")
    public_ca = tmp_path / "tls" / "internal-ca.pem"
    public_ca.parent.mkdir()
    public_ca.write_bytes((scoped / certificate).read_bytes())
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("knowledge")), tmp_path
    )
    runtime = assemble_knowledge_runtime_settings(resolved)
    assert runtime.external_embedding is not None
    assert resolved.credential_paths["knowledge_embedding_service"].is_relative_to(scoped)
    assert (
        RuntimeServiceSecretLoader(resolved)
        .load(runtime.external_embedding.credential_configured_path)
        .value
        == KEY
    )


def test_sdxl_service_hash_binds_two_test_credential_roots(tmp_path: Path) -> None:
    from image_correction.config import loopback_test_security_identity
    from image_correction.editor_concurrency_smoke import _service_config_sha256

    _root(tmp_path, "b3-one")
    _root(tmp_path, "b3-two")
    one = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("editor", "b3-one")), tmp_path
    )
    two = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("editor", "b3-two")), tmp_path
    )
    assert loopback_test_security_identity(one) != loopback_test_security_identity(two)
    assert _service_config_sha256(one) != _service_config_sha256(two)


def test_test_mode_qualifier_still_requires_an_images_edit_route(tmp_path: Path) -> None:
    from image_correction.images_edit_qualification import (
        ImagesEditQualificationError,
        select_served_binding,
    )

    _root(tmp_path, "b3-one")
    settings = RuntimeSettings.model_validate(_profile("editor"))
    with pytest.raises(ImagesEditQualificationError, match="enabled openai_images_edit route"):
        select_served_binding(settings, "sdxl-images-edit")


def test_served_report_refuses_missing_test_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import images_edit_served_evidence as served

    _root(tmp_path, "b3-one")
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_profile("editor")), tmp_path
    )
    report = {
        "schema_version": served.MICRO_BATCH_TLS_REPORT_SCHEMA_VERSION,
        "test": served.MICRO_BATCH_REPORT_TEST,
        "listener_mode": "micro_batch",
    }
    monkeypatch.setattr(served, "_load_report", lambda *_args: report)
    with pytest.raises(served.ServedReportError, match="test security schema"):
        served.validate_served_report(
            project_paths=resolved.project_paths,
            evidence_path=tmp_path / "runs" / "dummy.json",
            evidence=object(),  # type: ignore[arg-type]
            editor=resolved.settings.editor,
            service_id=None,
            binding=object(),  # type: ignore[arg-type]
            listener=resolved.settings.editor.local,
            credential_context=resolved,
            qualification=TEST_QUALIFICATION,
        )


def test_flux_and_qwen_http_hashes_include_test_identity_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import image_correction.flux2_private_http as flux_http
    import image_correction.qwen21_qualification as qwen_http
    from image_correction.config import load_runtime_settings

    project_root = Path(__file__).resolve().parents[2]
    flux = load_runtime_settings("configs/r1-private-flux-evaluation.example.yaml", project_root)
    flux_binding = SimpleNamespace(
        route_id="flux2-klein",
        base_report_sha256="1" * 64,
        service_report_sha256="2" * 64,
    )
    flux_baseline = flux_http.configuration_sha256(flux, flux_binding)
    monkeypatch.setattr(
        flux_http,
        "loopback_test_security_identity",
        lambda _resolved: {
            "mode": "temporary_credentials_v1",
            "credential_project_root": "test-root",
        },
    )
    assert flux_http.configuration_sha256(flux, flux_binding) != flux_baseline

    dev = load_runtime_settings("configs/dev.yaml", project_root)
    qwen_binding = SimpleNamespace(
        route_id="qwen-image",
        base_report_sha256="1" * 64,
        service_report_sha256="2" * 64,
    )
    qwen_baseline = qwen_http.http_configuration_sha256(dev, qwen_binding)
    monkeypatch.setattr(
        qwen_http,
        "loopback_test_security_identity",
        lambda _resolved: {
            "mode": "temporary_credentials_v1",
            "credential_project_root": "test-root",
        },
    )
    assert qwen_http.http_configuration_sha256(dev, qwen_binding) != qwen_baseline


def test_flux_and_qwen_service_hashes_include_test_identity_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_service_concurrency_smoke as flux_service
    import image_correction.qwen21_qualification as qwen_service
    from image_correction.config import load_runtime_settings, resolve_runtime_settings

    project_root = Path(__file__).resolve().parents[2]
    flux = load_runtime_settings("configs/r1-private-flux-evaluation.example.yaml", project_root)
    flux_baseline = flux_service._service_config_sha256(flux)
    monkeypatch.setattr(
        flux_service,
        "loopback_test_security_identity",
        lambda _resolved: {
            "mode": "temporary_credentials_v1",
            "credential_project_root": "test-root",
        },
    )
    assert flux_service._service_config_sha256(flux) != flux_baseline

    dev = load_runtime_settings("configs/dev.yaml", project_root)
    qwen_local = dev.settings.editor.local_services["qwen-image"]
    route_settings = dev.settings.model_copy(
        update={"editor": dev.settings.editor.model_copy(update={"local": qwen_local})}
    )
    qwen = resolve_runtime_settings(route_settings, project_root)
    qwen_baseline = qwen_service._service_config_sha256(qwen)
    monkeypatch.setattr(
        qwen_service,
        "loopback_test_security_identity",
        lambda _resolved: {
            "mode": "temporary_credentials_v1",
            "credential_project_root": "test-root",
        },
    )
    assert qwen_service._service_config_sha256(qwen) != qwen_baseline


@pytest.mark.parametrize("kind", PROFILES)
def test_each_service_inbound_uses_scoped_dummy_key_and_tls(tmp_path: Path, kind: str) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(_profile(kind)), tmp_path)
    if kind == "vlm":
        api = resolved.settings.vision.service
    elif kind == "sam3":
        api = resolved.settings.segmentation.service
    elif kind == "editor":
        api = resolved.settings.editor.local.service
    elif kind == "embedding":
        assert resolved.settings.embedding is not None
        api = resolved.settings.embedding.api
    elif kind == "knowledge":
        api = resolved.settings.knowledge.api
    else:
        api = resolved.settings.correction.service
    security = load_inbound_security(
        resolved.project_paths,
        inbound_api_key_file=api.inbound_api_key_file,
        tls=api.tls,
        credential_context=resolved,
    )
    assert security.api_key.value == KEY
    assert security.certificate_file.is_relative_to(scoped)
    assert security.private_key_file.is_relative_to(scoped)
    assert KEY not in repr(security)


def test_loopback_tls_verifies_ca_hostname_and_key_without_plaintext(tmp_path: Path) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    other = _root(tmp_path, "b3-two")
    self_signed_pair(other, "other")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(_profile("vlm")), tmp_path)
    service = resolved.settings.vision.service
    security = load_inbound_security(
        resolved.project_paths,
        inbound_api_key_file=service.inbound_api_key_file,
        tls=service.tls,
        credential_context=resolved,
    )
    app = FastAPI()

    @app.get("/private")
    def private() -> dict[str, bool]:
        return {"ok": True}

    with loopback_server(
        wrap_inbound_app(app, security, bearer=True), **security.uvicorn_kwargs()
    ) as base_url:
        trusted = ssl.create_default_context(cafile=str(security.certificate_file))
        with httpx.Client(verify=trusted, trust_env=False, timeout=5) as client:
            assert client.get(f"{base_url}/private").status_code == 401
            assert (
                client.get(
                    f"{base_url}/private", headers={"Authorization": f"Bearer {OTHER_KEY}"}
                ).status_code
                == 401
            )
            assert (
                client.get(
                    f"{base_url}/private", headers={"Authorization": f"Bearer {KEY}"}
                ).status_code
                == 200
            )
        wrong_ca = ssl.create_default_context(cafile=str(other / ".secrets" / "other.crt"))
        with (
            httpx.Client(verify=wrong_ca, trust_env=False, timeout=5) as client,
            pytest.raises(httpx.HTTPError),
        ):
            client.get(f"{base_url}/private")
        with (
            httpx.Client(verify=trusted, trust_env=False, timeout=5) as client,
            pytest.raises(httpx.HTTPError),
        ):
            client.get(base_url.replace("127.0.0.1", "localhost") + "/private")
        with (
            httpx.Client(trust_env=False, timeout=5) as client,
            pytest.raises(httpx.HTTPError),
        ):
            client.get(base_url.replace("https:", "http:") + "/private")


def test_loopback_tls_rejects_expired_leaf(tmp_path: Path) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    authority = new_authority("expired test CA")
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "127.0.0.1")]))
        .issuer_name(authority.certificate.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=2))
        .not_valid_after(now - dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(authority.key, hashes.SHA256())
    )
    write_owned(
        scoped,
        ".secrets/tls.crt",
        leaf.public_bytes(serialization.Encoding.PEM) + pem_certificate(authority),
    )
    write_owned(scoped, ".secrets/tls.key", pem_key(leaf_key))
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(_profile("vlm")), tmp_path)
    service = resolved.settings.vision.service
    security = load_inbound_security(
        resolved.project_paths,
        inbound_api_key_file=service.inbound_api_key_file,
        tls=service.tls,
        credential_context=resolved,
    )
    app = FastAPI()
    with loopback_server(app, **security.uvicorn_kwargs()) as base_url:
        trust = ssl.create_default_context(cadata=pem_certificate(authority).decode("ascii"))
        with (
            httpx.Client(verify=trust, trust_env=False, timeout=5) as client,
            pytest.raises(httpx.HTTPError),
        ):
            client.get(f"{base_url}/health")
