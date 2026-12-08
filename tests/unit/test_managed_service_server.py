"""CPU-only composition tests for the bounded R1 managed service runners."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

import image_correction.managed_service_server as server_module
from image_correction.managed_service_server import (
    ManagedServiceServerError,
    serve_editor_service,
    serve_sam3_service,
)
from image_correction.paths import ProjectPaths
from tests.support.signal_doubles import signal_settings


class _Service:
    def __init__(self, maximum: int = 2) -> None:
        self.config = SimpleNamespace(
            max_concurrent_requests=maximum, shutdown_timeout_seconds=9.0, worker_count=1
        )
        self.closed: list[float] = []

    def close(self, *, timeout_seconds: float) -> None:
        self.closed.append(timeout_seconds)


def _api(service_id: str) -> object:
    return SimpleNamespace(
        service_id=service_id,
        bind_host="127.0.0.1",
        port=8123,
        server_backlog=128,
        keep_alive_timeout_seconds=4,
        graceful_shutdown_seconds=12,
        access_log_enabled=False,
        proxy_headers_enabled=False,
        server_header_enabled=False,
        inbound_api_key_file=None,
        tls=SimpleNamespace(
            mode="none", certificate_file=None, private_key_file=None, trusted_proxy_addresses=()
        ),
        capability_evidence_path="runs/base.json",
        capability_evidence_sha256="a" * 64,
        concurrency_evidence_path="runs/concurrency.json",
        concurrency_evidence_sha256="b" * 64,
    )


def _managed_paths(tmp_path: Path) -> dict[str, Path]:
    return {"cache_root": tmp_path / ".cache", "temp_root": tmp_path / ".tmp"}


# The runners always pass the WP12-A1 transport keywords; plaintext loopback has no files.
_PLAINTEXT_TRANSPORT = {"ssl_certfile": None, "ssl_keyfile": None}


def test_sam3_runner_uses_configured_server_limits_and_releases_on_return(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _Service()
    resolved = SimpleNamespace(
        managed_paths=_managed_paths(tmp_path),
        project_paths=ProjectPaths(tmp_path),
        settings=signal_settings(
            segmentation=SimpleNamespace(deployment_mode="managed_local", service=_api("sam3"))
        ),
    )
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(server_module, "sam3_service_from_settings", lambda _resolved: service)
    monkeypatch.setattr(
        server_module,
        "create_sam3_app",
        lambda _service, *, authorization_value, signals: FastAPI(),
    )

    def run(_app: FastAPI, **kwargs: object) -> None:
        calls.append(kwargs)

    serve_sam3_service(resolved, run_server=run)

    assert calls == [
        {
            "host": "127.0.0.1",
            "port": 8123,
            "workers": 1,
            "backlog": 128,
            "timeout_keep_alive": 4,
            "timeout_graceful_shutdown": 12,
            "access_log": False,
            "proxy_headers": False,
            "server_header": False,
            "reload": False,
            "factory": False,
            "ws": "none",
            **_PLAINTEXT_TRANSPORT,
        }
    ]
    assert service.closed == [9.0]


def test_sam3_runner_releases_service_when_server_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _Service()
    resolved = SimpleNamespace(
        managed_paths=_managed_paths(tmp_path),
        project_paths=ProjectPaths(tmp_path),
        settings=signal_settings(
            segmentation=SimpleNamespace(deployment_mode="managed_local", service=_api("sam3"))
        ),
    )
    monkeypatch.setattr(server_module, "sam3_service_from_settings", lambda _resolved: service)
    monkeypatch.setattr(
        server_module,
        "create_sam3_app",
        lambda _service, *, authorization_value, signals: FastAPI(),
    )

    with pytest.raises(OSError, match="runner failed"):
        serve_sam3_service(
            resolved,
            run_server=lambda _app, **_kwargs: (_ for _ in ()).throw(OSError("runner failed")),
        )

    assert service.closed == [9.0]


def test_editor_runner_requires_selected_service_id_before_capability_load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpainting",
        allow_tf32=False,
        service=_api("sdxl-editor"),
    )
    resolved = SimpleNamespace(
        managed_paths=_managed_paths(tmp_path),
        settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
    )
    monkeypatch.setattr(
        server_module,
        "_load_editor_capabilities",
        lambda *_args: pytest.fail("must not inspect evidence for another service"),
    )

    with pytest.raises(ManagedServiceServerError, match="not configured"):
        serve_editor_service(
            resolved, service_id="other", run_server=lambda *_args, **_kwargs: None
        )


def test_editor_runner_composes_only_verified_capabilities_and_releases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _Service(maximum=3)
    images_edit = object()
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="sdxl_inpainting",
        allow_tf32=False,
        service=_api("sdxl-editor"),
        images_edit=images_edit,
    )
    resolved = SimpleNamespace(
        managed_paths=_managed_paths(tmp_path),
        project_paths=ProjectPaths(tmp_path),
        settings=signal_settings(editor=SimpleNamespace(local=local)),
    )
    expected_capabilities = object()
    calls: list[object] = []
    served: list[object] = []
    deferred: list[bool] = []
    monkeypatch.setattr(
        server_module, "_load_editor_capabilities", lambda *_args: expected_capabilities
    )
    monkeypatch.setattr(
        server_module,
        "editor_service_from_settings",
        lambda _resolved, *, capabilities, defer_time_shared_vram: (
            deferred.append(defer_time_shared_vram) or calls.append(capabilities) or service
        ),
    )
    monkeypatch.setattr(
        server_module,
        "create_editor_app",
        # R2 WP12-A2: the runner passes the route's served Images Edit settings.
        lambda _service, *, authorization_value, images_edit, signals: (
            served.append(images_edit) or FastAPI()
        ),
    )

    serve_editor_service(
        resolved,
        service_id="sdxl-editor",
        run_server=lambda _app, **kwargs: calls.append(kwargs),
    )

    assert calls[0] is expected_capabilities
    assert deferred == [True]
    assert calls[1] == {
        "host": "127.0.0.1",
        "port": 8123,
        "workers": 1,
        "backlog": 128,
        "timeout_keep_alive": 4,
        "timeout_graceful_shutdown": 12,
        "access_log": False,
        "proxy_headers": False,
        "server_header": False,
        "reload": False,
        "factory": False,
        "ws": "none",
        **_PLAINTEXT_TRANSPORT,
    }
    assert served == [images_edit]
    assert service.closed == [9.0]


def test_managed_service_environment_is_scoped_and_project_local(tmp_path: Path) -> None:
    resolved = SimpleNamespace(
        managed_paths=_managed_paths(tmp_path), project_paths=ProjectPaths(tmp_path)
    )
    original = os.environ.get("HF_HOME")
    original_marker = os.environ.get("IMAGE_CORRECTION_MANAGED_CACHE_ROOT")

    with server_module.managed_runtime_environment(resolved, "sam3"):
        assert Path(os.environ["HF_HOME"]).is_relative_to(tmp_path / ".cache" / "sam3")
        assert Path(os.environ["TEMP"]).is_relative_to(tmp_path / ".tmp" / "sam3")
        assert (tmp_path / ".cache" / "sam3").is_dir()
        assert (tmp_path / ".tmp" / "sam3").is_dir()

    assert os.environ.get("HF_HOME") == original
    assert os.environ.get("IMAGE_CORRECTION_MANAGED_CACHE_ROOT") == original_marker


def test_editor_evidence_requires_exact_configured_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    base = runs / "base.json"
    concurrency = runs / "concurrency.json"
    base.write_text("{}", encoding="utf-8")
    concurrency.write_text("{}", encoding="utf-8")
    api = _api("sdxl-editor")
    api.capability_evidence_sha256 = hashlib.sha256(base.read_bytes()).hexdigest()
    api.concurrency_evidence_sha256 = hashlib.sha256(concurrency.read_bytes()).hexdigest()
    paths = SimpleNamespace(
        root=tmp_path,
        resolve=lambda value, **_kwargs: tmp_path / value,
    )
    resolved = SimpleNamespace(
        project_paths=paths,
        component_paths={
            "editor_capability_evidence": base,
            "editor_concurrency_evidence": concurrency,
        },
    )
    seen: list[tuple[Path, Path, bytes, bytes]] = []

    def load_evidence(
        _resolved: object,
        one: Path,
        two: Path,
        **kwargs: object,
    ) -> object:
        seen.append(
            (
                one,
                two,
                kwargs["report_bytes"],  # type: ignore[arg-type]
                kwargs["service_concurrency_report_bytes"],  # type: ignore[arg-type]
            )
        )
        base.write_text('{"replaced":true}', encoding="utf-8")
        concurrency.write_text('{"replaced":true}', encoding="utf-8")
        return object()

    monkeypatch.setattr(
        server_module,
        "load_sdxl_editor_capabilities",
        load_evidence,
    )

    assert server_module._load_editor_capabilities(
        resolved, SimpleNamespace(backend="sdxl_inpainting"), api
    )
    assert seen == [(base, concurrency, b"{}", b"{}")]
    base.write_text("{}", encoding="utf-8")
    concurrency.write_text("{}", encoding="utf-8")
    resolved.component_paths["editor_concurrency_evidence"] = base
    with pytest.raises(ManagedServiceServerError, match="invalid"):
        server_module._load_editor_capabilities(
            resolved, SimpleNamespace(backend="sdxl_inpainting"), api
        )
    resolved.component_paths["editor_concurrency_evidence"] = concurrency
    api.concurrency_evidence_sha256 = "0" * 64
    with pytest.raises(ManagedServiceServerError, match="hash"):
        server_module._load_editor_capabilities(
            resolved, SimpleNamespace(backend="sdxl_inpainting"), api
        )


def test_editor_evidence_rejects_replacement_between_validation_and_open(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    evidence_path = runs / "base.json"
    replacement = runs / "replacement.json"
    evidence_path.write_text("{}", encoding="utf-8")
    replacement.write_text('{"replacement":true}', encoding="utf-8")
    api = _api("sdxl-editor")
    api.capability_evidence_sha256 = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    paths = SimpleNamespace(
        root=tmp_path,
        resolve=lambda value, **_kwargs: tmp_path / value,
    )
    resolved = SimpleNamespace(
        project_paths=paths,
        component_paths={"editor_capability_evidence": evidence_path},
    )
    real_open = server_module.os.open
    replaced = False

    def replace_before_open(path: Path, flags: int, *args: object) -> int:
        nonlocal replaced
        if Path(path) == evidence_path and not replaced:
            replaced = True
            os.replace(replacement, evidence_path)
        return real_open(path, flags, *args)

    monkeypatch.setattr(server_module.os, "open", replace_before_open)

    with pytest.raises(ManagedServiceServerError, match="invalid"):
        server_module._verified_evidence(resolved, api, "capability_evidence")

    assert replaced


def _leased_sam_resolved(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        managed_paths=_managed_paths(tmp_path),
        project_paths=ProjectPaths(tmp_path),
        settings=signal_settings(
            segmentation=SimpleNamespace(deployment_mode="managed_local", service=_api("sam3"))
        ),
    )


def _publishing_attach(directory: Path) -> object:
    from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy

    def attach(*_args: object, **_kwargs: object) -> GpuLeaseManager:
        manager = GpuLeaseManager(GpuLeasePolicy("host_lease", directory, 5.0, label="sam3"))
        manager.publish_protocol()
        return manager

    return attach


@pytest.mark.parametrize("fail", [False, True])
def test_a_stopped_sam3_service_withdraws_its_lease_protocol_declaration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail: bool
) -> None:
    """Review P3: a decommissioned peer must not stay protocol-ready forever."""

    directory = tmp_path / "leases"
    monkeypatch.setattr(server_module, "sam3_service_from_settings", lambda _r: _Service())
    monkeypatch.setattr(
        server_module,
        "create_sam3_app",
        lambda _service, *, authorization_value, signals: FastAPI(),
    )
    monkeypatch.setattr(server_module, "_attach_gpu_leases", _publishing_attach(directory))

    def run(_app: FastAPI, **_kwargs: object) -> None:
        assert len(tuple(directory.glob("protocol-v4-sam3.*"))) == 1
        if fail:
            raise OSError("runner failed")

    if fail:
        with pytest.raises(OSError, match="runner failed"):
            serve_sam3_service(_leased_sam_resolved(tmp_path), run_server=run)
    else:
        serve_sam3_service(_leased_sam_resolved(tmp_path), run_server=run)
    assert not tuple(directory.glob("protocol-v4-sam3.*"))
