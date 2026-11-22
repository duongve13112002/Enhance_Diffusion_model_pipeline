"""R2 WP12-A1: standalone service profiles, listener security and GPU-sharing settings."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

import image_correction.config as config_module
from image_correction import sam3_artifacts
from image_correction.config import (
    SERVICE_PROFILE_KINDS,
    ConfigurationError,
    GpuSharingSettings,
    ManagedServiceApiSettings,
    ModelSetupSettings,
    RuntimeSettings,
    ServiceTlsSettings,
    load_runtime_settings,
    load_service_settings,
    resolve_runtime_settings,
    validate_service_listener,
)
from tests.support.bootstrap_budgets import committed_model_setup
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.tracked_configs import tracked_configs

EXAMPLES = {
    "dino": "configs/services/dino.example.yaml",
    "ocr": "configs/services/ocr.example.yaml",
    "sam3": "configs/services/sam3.example.yaml",
    "editor": "configs/services/editor-sdxl.example.yaml",
    "vlm": "configs/services/vlm.example.yaml",
    "knowledge": "configs/services/knowledge.example.yaml",
    "embedding": "configs/services/embedding.example.yaml",
    "correction": "configs/services/correction.example.yaml",
}


def _payload(project_root: Path, name: str) -> dict[str, Any]:
    return load_runtime_settings(name, project_root).settings.model_dump(mode="python")


def _tls(mode: str = "none", **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "mode": mode,
        "certificate_file": None,
        "private_key_file": None,
        "trusted_proxy_addresses": [],
    }
    values.update(overrides)
    return values


def _service_tls() -> dict[str, object]:
    return _tls(
        "service",
        certificate_file="./.secrets/test-tls.crt",
        private_key_file="./.secrets/test-tls.key",
    )


def test_every_service_kind_has_a_loadable_standalone_example(project_root: Path) -> None:
    from image_correction.dino_settings import load_dino_service_settings
    from image_correction.ocr_settings import load_ocr_service_settings

    assert set(EXAMPLES) == set(SERVICE_PROFILE_KINDS)
    for kind, name in EXAMPLES.items():
        if kind == "dino":
            resolved = load_dino_service_settings(name, project_root)
        elif kind == "ocr":
            resolved = load_ocr_service_settings(name, project_root)
        else:
            resolved = load_service_settings(name, project_root, kind)  # type: ignore[arg-type]
        assert resolved.settings.service_profile == kind
        assert resolved.config_path == (project_root / name).resolve()


def test_serve_loader_rejects_another_kinds_profile_but_accepts_the_full_dev_profile(
    project_root: Path,
) -> None:
    with pytest.raises(ConfigurationError, match="sam3 service profile, not editor"):
        load_service_settings(EXAMPLES["sam3"], project_root, "editor")
    full = load_service_settings("configs/dev.yaml", project_root, "sam3")
    assert full.settings.service_profile is None


def test_yaml_profiles_must_declare_service_profile_and_full_profiles_segmentation(
    project_root: Path,
    project_tmp: Path,
) -> None:
    configs = project_tmp / "configs"
    configs.mkdir()
    text = (project_root / "configs" / "dev.yaml").read_text(encoding="utf-8")
    assert "\nservice_profile: null\n" in text
    (configs / "missing-kind.yaml").write_text(
        text.replace("\nservice_profile: null\n", "\n"), encoding="utf-8"
    )
    with pytest.raises(ConfigurationError, match="service_profile explicitly"):
        load_runtime_settings("configs/missing-kind.yaml", project_tmp)
    payload = yaml.safe_load(text)
    del payload["segmentation"]
    (configs / "missing-segmentation.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="must declare segmentation"):
        load_runtime_settings("configs/missing-segmentation.yaml", project_tmp)


def test_standalone_profile_rejects_unrelated_or_missing_sections(project_root: Path) -> None:
    sam3 = _payload(project_root, EXAMPLES["sam3"])
    with pytest.raises(ValueError, match="unrelated sections"):
        RuntimeSettings.model_validate(
            {**sam3, "editor": _payload(project_root, EXAMPLES["editor"])["editor"]}
        )
    without = {key: value for key, value in sam3.items() if key != "segmentation"}
    with pytest.raises(ValueError, match="lacks sections"):
        RuntimeSettings.model_validate(without)


def test_standalone_profile_validates_only_its_own_sections(project_root: Path) -> None:
    # A SAM 3 profile never carries the vision, editor or knowledge sections, so an
    # invalid editor elsewhere on the host cannot block it from starting.
    sam3 = load_runtime_settings(EXAMPLES["sam3"], project_root).settings
    assert sam3.vision is None
    assert sam3.knowledge is None
    assert sam3.correction is None
    assert sam3.editor.local is None


@pytest.mark.parametrize(
    ("kind", "section", "donor", "match"),
    [
        ("sam3", "segmentation", "configs/external-sam3.example.yaml", "own a managed"),
        # Only ``vision`` is swapped, so the unchanged ``vlm`` descriptors no longer match it
        # (R3-VLM-SELECT cross-check, which runs before the role check); the next test swaps both.
        (
            "vlm",
            "vision",
            "configs/external-qwen.example.yaml",
            "descriptor_connection_identity_mismatch",
        ),
        ("correction", "segmentation", "configs/dev.yaml", "external endpoint bindings"),
    ],
)
def test_standalone_profile_must_own_its_role(
    project_root: Path, kind: str, section: str, donor: str, match: str
) -> None:
    payload = _payload(project_root, EXAMPLES[kind])
    payload[section] = _payload(project_root, donor)[section]
    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(payload)


def test_embedding_standalone_profile_must_own_a_managed_engine(project_root: Path) -> None:
    payload = _payload(project_root, EXAMPLES["embedding"])
    donor = _payload(project_root, "configs/external-knowledge.example.yaml")
    payload["embedding"]["engine"] = donor["knowledge"]["embedding"]
    with pytest.raises(ValueError, match="owns a managed_local binding"):
        RuntimeSettings.model_validate(payload)
    # The knowledge section is not part of an embedding profile any more (decision 364).
    payload = _payload(project_root, EXAMPLES["embedding"])
    payload["knowledge"] = donor["knowledge"]
    with pytest.raises(ValueError, match="unrelated sections"):
        RuntimeSettings.model_validate(payload)


def test_vlm_standalone_profile_with_external_vision_must_own_a_managed_gateway(
    project_root: Path,
) -> None:
    payload = _payload(project_root, EXAMPLES["vlm"])
    donor = _payload(project_root, "configs/external-qwen.example.yaml")
    payload["vision"] = donor["vision"]
    payload["vlm"] = donor["vlm"]
    with pytest.raises(ValueError, match="managed or attached gateway"):
        RuntimeSettings.model_validate(payload)


def test_full_profile_cannot_use_dedicated_gpu_sharing(project_root: Path) -> None:
    payload = _payload(project_root, "configs/dev.yaml")
    # B3: dedicated is ``resources.share: exclusive`` with a wait-free host-set lease.
    payload["segmentation"]["resources"]["share"] = "exclusive"
    payload["segmentation"]["gpu_lease"] = {
        "lease_directory": "./.tmp/gpu-leases",
        "lease_timeout_seconds": None,
        "host_service_set": "./configs/hosts/gpu-host.example.yaml",
    }
    with pytest.raises(ValueError, match="requires a standalone service profile"):
        RuntimeSettings.model_validate(payload)


def test_tls_settings_fail_closed_per_mode() -> None:
    assert ServiceTlsSettings.model_validate(_service_tls()).mode == "service"
    proxy = ServiceTlsSettings.model_validate(
        _tls("proxy", trusted_proxy_addresses=["127.0.0.1", "::1/128"])
    )
    assert proxy.trusted_proxy_addresses == ("127.0.0.1", "::1/128")
    for payload, match in (
        (_tls("service"), "certificate file and a private key"),
        (
            _tls("service", certificate_file="./certs/a.crt", private_key_file="./.secrets/a.key"),
            "direct child",
        ),
        (
            _tls("service", certificate_file="./.secrets/a", private_key_file="./.secrets/a"),
            "separate files",
        ),
        (_tls("none", certificate_file="./.secrets/a.crt"), "only service TLS"),
        (_tls("none", trusted_proxy_addresses=["127.0.0.1"]), "only proxy TLS"),
        (_tls("proxy"), "explicit trusted proxy"),
        (_tls("proxy", trusted_proxy_addresses=["10.0.0.5"]), "loopback addresses"),
        (_tls("proxy", trusted_proxy_addresses=["localhost"]), "explicit IP or CIDR"),
        (_tls("proxy", trusted_proxy_addresses=["*"]), "explicit IP or CIDR"),
        (_tls("proxy", trusted_proxy_addresses=["127.0.0.1", "127.0.0.1/32"]), "unique"),
    ):
        with pytest.raises(ValueError, match=match):
            ServiceTlsSettings.model_validate(payload)


def test_listener_rules_require_tls_and_key_for_remote_binds() -> None:
    none = ServiceTlsSettings.model_validate(_tls())
    service = ServiceTlsSettings.model_validate(_service_tls())
    proxy = ServiceTlsSettings.model_validate(_tls("proxy", trusted_proxy_addresses=["127.0.0.1"]))
    key = "./.secrets/test.api-key"

    def check(**overrides: object) -> None:
        values: dict[str, object] = {
            "label": "test",
            "bind_host": "127.0.0.1",
            "allow_remote_bind": False,
            "tls": none,
            "inbound_api_key_file": None,
            "proxy_headers_enabled": False,
        }
        values.update(overrides)
        validate_service_listener(**values)  # type: ignore[arg-type]

    check()
    check(inbound_api_key_file=key)
    check(bind_host="0.0.0.0", allow_remote_bind=True, tls=service, inbound_api_key_file=key)
    check(tls=proxy, inbound_api_key_file=key, proxy_headers_enabled=True)
    for overrides, match in (
        ({"bind_host": "0.0.0.0"}, "explicit approval"),
        ({"bind_host": "svc.example", "allow_remote_bind": True}, "IP address literal"),
        (
            {"bind_host": "0.0.0.0", "allow_remote_bind": True, "inbound_api_key_file": key},
            "requires service TLS",
        ),
        (
            {"bind_host": "0.0.0.0", "allow_remote_bind": True, "tls": service},
            "inbound API key file",
        ),
        ({"tls": proxy, "proxy_headers_enabled": True}, "proxy TLS for the test"),
        ({"inbound_api_key_file": "./keys/test.api-key"}, "direct child"),
        ({"proxy_headers_enabled": True}, "exactly in proxy TLS mode"),
        ({"tls": proxy, "inbound_api_key_file": key}, "exactly in proxy TLS mode"),
    ):
        with pytest.raises(ValueError, match=match):
            check(**overrides)


def _managed_api(**overrides: object) -> ManagedServiceApiSettings:
    values: dict[str, object] = {
        "service_id": "sam3",
        "bind_host": "127.0.0.1",
        "port": 8090,
        "allow_remote_bind": False,
        "inbound_api_key_file": None,
        "tls": _tls(),
        "server_backlog": 256,
        "keep_alive_timeout_seconds": 5,
        "graceful_shutdown_seconds": 20,
        "access_log_enabled": True,
        "proxy_headers_enabled": False,
        "server_header_enabled": False,
    }
    values.update(overrides)
    return ManagedServiceApiSettings.model_validate(values)


def test_managed_client_url_stays_on_loopback_and_matches_tls() -> None:
    _managed_api().validate_client_url("http://127.0.0.1:8090/v1", label="sam")
    remote = _managed_api(
        bind_host="0.0.0.0",
        allow_remote_bind=True,
        inbound_api_key_file="./.secrets/test.api-key",
        tls=_service_tls(),
    )
    remote.validate_client_url("https://127.0.0.1:8090/v1", label="sam")
    with pytest.raises(ValueError, match="scheme must match"):
        remote.validate_client_url("http://127.0.0.1:8090/v1", label="sam")
    with pytest.raises(ValueError, match="must match its configured base URL"):
        remote.validate_client_url("https://127.0.0.1:9000/v1", label="sam")
    specific = _managed_api(
        bind_host="10.0.0.5",
        allow_remote_bind=True,
        inbound_api_key_file="./.secrets/test.api-key",
        tls=_service_tls(),
    )
    with pytest.raises(ValueError, match="wildcard address"):
        specific.validate_client_url("https://127.0.0.1:8090/v1", label="sam")


def _sharing(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "mode": "host_lease",
        "lease_directory": "./.tmp/gpu-leases",
        "lease_timeout_seconds": 30.0,
        "host_service_set": None,
    }
    values.update(overrides)
    return values


def test_gpu_sharing_settings_fail_closed() -> None:
    assert GpuSharingSettings.model_validate(_sharing()).lease_timeout_seconds == 30.0
    dedicated = GpuSharingSettings.model_validate(
        _sharing(
            mode="dedicated",
            lease_timeout_seconds=None,
            host_service_set="./configs/hosts/a.yaml",
        )
    )
    assert dedicated.mode == "dedicated"
    # Decision 315 (B2): no source ceiling; values above the removed 3600 s bound load.
    for accepted in (3600.5, 7200.0):
        sharing = GpuSharingSettings.model_validate(_sharing(lease_timeout_seconds=accepted))
        assert sharing.lease_timeout_seconds == accepted
    for overrides, match in (
        ({"mode": "dedicated", "lease_timeout_seconds": None}, "declared host service set"),
        ({"mode": "dedicated", "host_service_set": "./configs/hosts/a.yaml"}, "never waits"),
        ({"lease_timeout_seconds": None}, "finite lease timeout"),
        ({"lease_timeout_seconds": 0.0}, "greater than 0"),
        ({"lease_timeout_seconds": -1.0}, "greater than 0"),
        ({"lease_timeout_seconds": float("inf")}, "finite"),
        ({"lease_timeout_seconds": float("nan")}, "greater than 0|finite"),
        ({"mode": "budgeted"}, "budgeted GPU sharing requires a declared host profile"),
        ({"lease_directory": "./runs/leases"}, ".tmp subdirectory"),
        ({"lease_directory": "./.tmp"}, ".tmp subdirectory"),
        ({"lease_directory": "./.tmp/../x"}, ".tmp subdirectory"),
        ({"host_service_set": "./configs/a.yaml"}, "configs/hosts"),
        ({"host_service_set": "./configs/hosts/a.json"}, "configs/hosts"),
    ):
        with pytest.raises(ValueError, match=match):
            GpuSharingSettings.model_validate(_sharing(**overrides))
    missing = _sharing()
    del missing["lease_timeout_seconds"]
    with pytest.raises(ValueError, match="lease_timeout_seconds"):
        GpuSharingSettings.model_validate(missing)


@pytest.mark.parametrize("section", ["segmentation", "editor", "vision", "embedding"])
def test_every_gpu_service_requires_sharing_below_its_deadline(
    project_root: Path, section: str
) -> None:
    # The managed knowledge embedding binds a lease; the tracked dev profile uses the loopback
    # service.
    payload = managed_knowledge_dev_payload(project_root)

    def targets(data: dict[str, Any]) -> list[dict[str, Any]]:
        if section == "editor":
            # The legacy block mirrors its ``sdxl`` twin on one listener (QA P3-3).
            return [data["editor"]["local"], data["editor"]["local_services"]["sdxl"]]
        if section == "embedding":
            return [data["knowledge"]["embedding"]]
        return [data[section]]

    # Every GPU service binds ``resources`` + ``gpu_lease`` (R-255; SAM 3, VLM, editor: B3): the
    # sharing mode is ``resources.share`` (time_shared here), so only the lease is assigned.
    key = "gpu_lease"

    def assign(data: dict[str, Any], value: dict[str, object] | None) -> None:
        for block in targets(data):
            if value is not None:
                value = {name: item for name, item in value.items() if name != "mode"}
            block[key] = copy.deepcopy(value)

    missing = copy.deepcopy(payload)
    assign(missing, None)
    with pytest.raises(ValueError, match="requires an explicit gpu_lease block"):
        RuntimeSettings.model_validate(missing)
    slow = copy.deepcopy(payload)
    assign(slow, _sharing(lease_timeout_seconds=3600.0))
    with pytest.raises(ValueError, match="shorter than its deadline"):
        RuntimeSettings.model_validate(slow)
    overridden = copy.deepcopy(payload)
    assign(overridden, _sharing(lease_timeout_seconds=12.5, lease_directory="./.tmp/other-leases"))
    settings = RuntimeSettings.model_validate(overridden)
    sharing = targets(settings.model_dump(mode="python"))[0][key]
    assert sharing["lease_timeout_seconds"] == 12.5
    assert sharing["lease_directory"] == "./.tmp/other-leases"


def test_external_services_cannot_claim_gpu_sharing(project_root: Path) -> None:
    payload = _payload(project_root, EXAMPLES["correction"])
    RuntimeSettings.model_validate(payload)
    lease = {name: item for name, item in _sharing().items() if name != "mode"}
    for section in ("segmentation", "vision"):
        broken = copy.deepcopy(payload)
        broken[section]["gpu_lease"] = lease  # B3: the lease block is the claim
        with pytest.raises(ValueError) as caught:
            RuntimeSettings.model_validate(broken)
        assert "no longer accepts" not in str(caught.value)


def test_model_setup_stale_lock_age_is_required_bounded_and_forwarded(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every other required budget comes from the committed profile, so the two waits under test
    # are the only missing or changed values.
    base = {
        key: value
        for key, value in committed_model_setup().items()
        if key not in {"bootstrap_stale_lock_seconds", "bootstrap_lock_timeout_seconds"}
    }
    with pytest.raises(ValueError, match="bootstrap_stale_lock_seconds"):
        ModelSetupSettings.model_validate(base)
    for value in (0.5, float("inf"), float("nan"), "3600", None):
        with pytest.raises(ValueError):
            ModelSetupSettings.model_validate(
                {
                    **base,
                    "bootstrap_stale_lock_seconds": value,
                    "bootstrap_lock_timeout_seconds": 30.0,
                }
            )
    # QA P3-9: the acquisition lock wait is required and bounded too.
    with pytest.raises(ValueError, match="bootstrap_lock_timeout_seconds"):
        ModelSetupSettings.model_validate({**base, "bootstrap_stale_lock_seconds": 3600.0})
    for value in (0.0, -1.0, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            ModelSetupSettings.model_validate(
                {
                    **base,
                    "bootstrap_stale_lock_seconds": 3600.0,
                    "bootstrap_lock_timeout_seconds": value,
                }
            )
    # Decision 315: both waits are profile values with no one-day source ceiling.
    above = ModelSetupSettings.model_validate(
        {
            **base,
            "bootstrap_stale_lock_seconds": 86_400.5,
            "bootstrap_lock_timeout_seconds": 86_400.5,
        }
    )
    assert (above.bootstrap_stale_lock_seconds, above.bootstrap_lock_timeout_seconds) == (
        86_400.5,
        86_400.5,
    )

    payload = _payload(project_root, "configs/dev.yaml")
    payload["model_setup"]["bootstrap_stale_lock_seconds"] = 77.25
    payload["model_setup"]["bootstrap_lock_timeout_seconds"] = 12.5
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    seen: dict[str, object] = {}

    class RecordingBootstrapper:
        def __init__(self, *_args: object, **kwargs: object) -> None:
            seen.update(kwargs)

        def ensure(self, manifest: object) -> object:
            return manifest

    monkeypatch.setattr(sam3_artifacts, "ArtifactBootstrapper", RecordingBootstrapper)
    sam3_artifacts.bootstrap_sam3_snapshot(resolved, allow_download=True)
    assert seen["stale_lock_seconds"] == 77.25
    assert seen["lock_timeout_seconds"] == 12.5
    sam3_artifacts.bootstrap_sam3_snapshot(resolved, allow_download=False)
    assert seen["stale_lock_seconds"] is None
    assert seen["lock_timeout_seconds"] is None
    # Every tracked profile that declares model_setup states the lock wait explicitly.
    for path in [
        *tracked_configs(project_root, "*.yaml", recursive=False),
        *tracked_configs(project_root, "*.yaml", subdir="configs/services", recursive=False),
    ]:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if document.get("model_setup") is not None:
            assert "bootstrap_lock_timeout_seconds" in document["model_setup"], path.name


def test_profiles_without_model_setup_refuse_acquisition(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/external-sam3.example.yaml", project_root)
    assert resolved.settings.model_setup is None
    assert "huggingface" not in resolved.credential_paths
    with pytest.raises(ConfigurationError, match="model_setup is not configured"):
        resolved.settings.require_model_setup()


@pytest.mark.parametrize("section", ["knowledge", "correction"])
def test_gateway_actor_binds_one_key_to_one_identity(project_root: Path, section: str) -> None:
    payload = _payload(project_root, EXAMPLES[section])
    listener = (
        payload["knowledge"]["api"] if section == "knowledge" else payload["correction"]["service"]
    )
    assert listener["gateway_actor_id"].endswith("-gateway")
    for overrides, match in (
        ({"gateway_actor_id": None}, "requires a gateway actor ID"),
        ({"gateway_actor_id": "bad actor"}, "gateway actor identity is invalid"),
        (
            {"trusted_gateway_required": False, "development_actor_id": "dev"},
            "development identity requires a plain loopback",
        ),
    ):
        broken = copy.deepcopy(payload)
        target = (
            broken["knowledge"]["api"]
            if section == "knowledge"
            else broken["correction"]["service"]
        )
        target.update(overrides)
        with pytest.raises(ValueError, match=match):
            RuntimeSettings.model_validate(broken)
    loopback = copy.deepcopy(payload)
    target = (
        loopback["knowledge"]["api"]
        if section == "knowledge"
        else loopback["correction"]["service"]
    )
    target.update(
        bind_host="127.0.0.1",
        allow_remote_bind=False,
        inbound_api_key_file=None,
        tls=_tls(),
        gateway_actor_id="orphan-actor",
    )
    with pytest.raises(ValueError, match="requires trusted-gateway mode and a key file"):
        RuntimeSettings.model_validate(loopback)


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"port": 8080}, "collides with a managed replica port"),
        ({"max_concurrent_requests": 3}, "exceeds the replicas' parallel slots"),
        (
            {"max_request_bytes": 1_048_576, "max_json_schema_bytes": 1_048_576},
            "cannot carry the image budget",
        ),
        ({"max_response_bytes": 1_024}, "undercuts the vision response limit"),
        ({"request_timeout_seconds": 200.0}, "cover replica startup plus inference"),
        ({"graceful_shutdown_seconds": 19}, "cover both replica stop phases"),
        ({"bind_host": "0.0.0.0", "tls": _tls()}, "requires service TLS"),
    ],
)
def test_vision_gateway_bounds_follow_the_managed_replicas(
    project_root: Path, overrides: dict[str, object], match: str
) -> None:
    payload = _payload(project_root, EXAMPLES["vlm"])
    payload["vision"]["service"].update(overrides)
    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(payload)


def test_vision_gateway_requires_managed_vision(project_root: Path) -> None:
    payload = _payload(project_root, EXAMPLES["correction"])
    payload["vision"]["service"] = _payload(project_root, EXAMPLES["vlm"])["vision"]["service"]
    with pytest.raises(ValueError, match="only managed-local vision"):
        RuntimeSettings.model_validate(payload)


def test_example_host_service_set_names_every_gpu_example(project_root: Path) -> None:
    host = yaml.safe_load(
        (project_root / "configs" / "hosts" / "gpu-host.example.yaml").read_text(encoding="utf-8")
    )
    members = {member["kind"]: member["profile"] for member in host["members"]}
    assert members == {
        kind: f"./{EXAMPLES[kind]}" for kind in ("sam3", "editor", "vlm", "embedding")
    }


def _outbound_key_bindings(node: object, found: list[tuple[str, str]]) -> None:
    """Collect ``(downstream host, key file)`` for every keyed outbound binding."""

    from urllib.parse import urlsplit

    if isinstance(node, dict):
        base_url, key_file = node.get("base_url"), node.get("service_api_key_file")
        endpoints = node.get("endpoints")
        if base_url is None and isinstance(endpoints, list) and len(endpoints) == 1:
            base_url = endpoints[0].get("url")
        if isinstance(base_url, str) and isinstance(key_file, str):
            found.append((str(urlsplit(base_url).hostname), key_file))
        for value in node.values():
            _outbound_key_bindings(value, found)
    elif isinstance(node, list):
        for value in node:
            _outbound_key_bindings(value, found)


def test_correction_example_uses_one_key_file_per_downstream_service(project_root: Path) -> None:
    """QA P3-11: a key file authenticates exactly one downstream service, and vice versa."""

    raw = yaml.safe_load((project_root / EXAMPLES["correction"]).read_text(encoding="utf-8"))
    bindings: list[tuple[str, str]] = []
    _outbound_key_bindings(raw, bindings)
    hosts = {host for host, _ in bindings}
    assert {"qwen.internal.example", "sam3.internal.example", "editor.internal.example"} <= hosts
    for host in hosts:
        assert len({key for other, key in bindings if other == host}) == 1, host
    for key in {key for _, key in bindings}:
        assert len({host for host, other in bindings if other == key}) == 1, key
    inbound = raw["correction"]["service"]["inbound_api_key_file"]
    provider = raw["editor"]["gemini"]["api_key_file"]
    outbound = {key for _, key in bindings}
    assert inbound not in outbound and provider not in outbound and inbound != provider


def test_outbound_key_files_are_never_shared_between_listeners(project_root: Path) -> None:
    """QA round 2 item 6: a shared key across different listeners fails validation."""

    payload = _payload(project_root, EXAMPLES["correction"])
    # The example's one editor binding is its Images Edit route (QA P2-3).
    editor_binding = payload["editor"]["openai_images_routes"]["editor-images-edit"]
    assert editor_binding["service_api_key_file"] == "./.secrets/editor-service.api-key"
    RuntimeSettings.model_validate(payload)
    segmentation_key = payload["segmentation"]["service_api_key_file"]
    message = "must not be shared by bindings to different service listeners"
    for spelling in (
        segmentation_key,
        segmentation_key.removeprefix("./").upper().replace(".SECRETS", ".secrets"),
        segmentation_key.replace("/", "\\"),
    ):
        shared = copy.deepcopy(payload)
        shared["vision"]["service_api_key_file"] = spelling
        with pytest.raises(ValueError, match=message):
            RuntimeSettings.model_validate(shared)
    # The same host on another port is another listener.
    moved = copy.deepcopy(payload)
    editor_url = moved["editor"]["openai_images_routes"]["editor-images-edit"]["base_url"]
    moved_url = editor_url.replace(":8443", ":9443")
    assert moved_url != editor_url
    moved["segmentation"]["endpoints"] = [{"url": moved_url}]
    moved["segmentation"]["service_api_key_file"] = editor_binding["service_api_key_file"]
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(moved)
    # QA round 3 P3-B: inbound and provider keys join the check, case-insensitively.
    inbound = payload["correction"]["service"]["inbound_api_key_file"]
    provider = payload["editor"]["gemini"]["api_key_file"]
    for field, reused in (
        ("service_api_key_file", inbound),
        ("service_api_key_file", inbound.upper().replace(".SECRETS", ".secrets")),
        ("service_api_key_file", provider),
    ):
        crossed = copy.deepcopy(payload)
        crossed["segmentation"][field] = reused
        with pytest.raises(ValueError, match=message):
            RuntimeSettings.model_validate(crossed)
    provider_as_inbound = copy.deepcopy(payload)
    provider_as_inbound["correction"]["service"]["inbound_api_key_file"] = provider
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(provider_as_inbound)
    # One editor runner may repeat its inbound key across its bindings; two runners
    # (different ``service_id``) may not share one.
    RuntimeSettings.model_validate(_payload(project_root, EXAMPLES["editor"]))
    dev = _payload(project_root, "configs/dev.yaml")
    runners = {
        entry["service"]["service_id"]: entry
        for entry in dev["editor"]["local_services"].values()
        if entry.get("service") is not None
    }
    assert {"flux2-klein-editor", "qwen-image-editor"} <= set(runners)
    for service_id in ("flux2-klein-editor", "qwen-image-editor"):
        runners[service_id]["service"]["inbound_api_key_file"] = "./.secrets/editor-inbound.api-key"
    # R2 WP12-A2: each keyed listener's Images Edit binding carries that listener's key.
    # Routes are derived by listener, so every route on a keyed listener carries its key.
    keyed_listeners = {
        config_module._outbound_listener(entry["base_url"])
        for service_id, entry in (
            (item["service"]["service_id"], item)
            for item in dev["editor"]["local_services"].values()
            if item.get("service") is not None
        )
        if service_id in {"flux2-klein-editor", "qwen-image-editor"}
    }
    bound = [
        route
        for route in dev["editor"]["openai_images_routes"].values()
        if route["base_url"] is not None
        and config_module._outbound_listener(route["base_url"]) in keyed_listeners
    ]
    assert len(bound) >= 3
    for route in bound:
        route["service_api_key_file"] = "./.secrets/editor-inbound.api-key"
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(dev)
    # A default port spelled explicitly is the same listener.
    assert config_module._outbound_listener("https://a.example/v1") == (
        config_module._outbound_listener("HTTPS://A.example:443/v1")
    )
