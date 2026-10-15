"""CPU tests of the capacity-one Qwen-Image-2.1 listener binding (R2 WP12-B2b decision 56).

Evidence class: ``unit`` and ``contract``. The base report comes from the real Qwen
qualification runner driven by the explicitly labelled adapter test doubles of
``test_qwen21_qualification`` (fixture ``fakes``); it is not live inference evidence. The
managed service is constructed for real and closed without loading a model.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_qwen21_editor import _tokenizer_loader, qwen_config
from test_qwen21_qualification import _png, _probe, _profile_size, fakes  # noqa: F401

import image_correction.editor_service as editor_service_module
import image_correction.managed_service_server as server_module
import image_correction.qwen21_capacity_one as capacity
import image_correction.qwen21_editor as qwen_editor_module
import image_correction.qwen21_qualification as q
from image_correction import cli
from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_contracts import ConcurrencyMode, MaskTransport, ReferenceSupport
from image_correction.editor_service import _QUALIFICATION_BASE_PREFIXES
from image_correction.qwen21_editor import QWEN21_RUNTIME_REVISION
from tests.config_factories import gguf_package_identity

LISTENER = "qwen-image-2048"
QWEN_IDENTITY = gguf_package_identity("qwen_image_2_1")
SERVICE_ID = "qwen-image-2048-editor"


@pytest.fixture
def run_dir(project_root: Path) -> Iterator[str]:
    relative = f"runs/test-qwen21-capacity-one-{uuid.uuid4().hex[:12]}"
    yield relative
    shutil.rmtree(project_root / relative, ignore_errors=True)


def _dev(project_root: Path) -> Any:
    return load_runtime_settings("configs/dev.yaml", project_root)


def _bound(project_root: Path, evidence: Path, sha256: str) -> Any:
    payload = _dev(project_root).settings.model_dump(mode="python")
    service = payload["editor"]["local_services"][LISTENER]["service"]
    service["capability_evidence_path"] = "./" + evidence.relative_to(project_root).as_posix()
    service["capability_evidence_sha256"] = sha256
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


def _base_report(project_root: Path, run_dir: str) -> Path:
    """Run the real base qualification for the 2048 listener with adapter test doubles."""

    loaded = _dev(project_root)
    resolved = q._route_resolved(loaded, loaded.settings.editor.local_services[LISTENER])
    assert _profile_size(resolved) == (2048, 2048)
    source = project_root / run_dir / "input" / "source.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(_png((40, 80, 120), size=_profile_size(resolved)))
    base = q.run_qwen21_live_qualification(
        resolved,
        f"{run_dir}/input/source.png",
        f"{run_dir}/base",
        prompt="Paint the mug cobalt blue.",
        seed=7,
        resource_inventory_probe=_probe,
    )
    assert (base.source_width, base.source_height) == (2048, 2048)
    return project_root / run_dir / "base" / q.BASE_REPORT


@pytest.mark.usefixtures("fakes")
def test_capacity_one_listener_mints_a_single_request_capability_and_service(
    project_root: Path, run_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_path = _base_report(project_root, run_dir)
    digest = hashlib.sha256(base_path.read_bytes()).hexdigest()
    bound = _bound(project_root, base_path, digest)

    binding = capacity.load_qwen21_capacity_one_binding(bound, LISTENER)
    capabilities = binding.capabilities
    assert capabilities.capability_id.startswith(capacity.QWEN21_SINGLE_REQUEST_PREFIX)
    # Not a qualification-only base capability, which a serving process refuses.
    assert not any(
        capabilities.capability_id.startswith(prefix)
        for prefix in _QUALIFICATION_BASE_PREFIXES.values()
    )
    assert capabilities.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert capabilities.max_concurrent_requests == 1
    assert capabilities.concurrency_evidence is None
    assert capabilities.mask_transport is MaskTransport.NONE
    assert capabilities.reference_support is ReferenceSupport.NONE
    assert capabilities.runtime_revision == QWEN21_RUNTIME_REVISION
    assert binding.base_report_sha256 == digest
    assert (binding.source_width, binding.source_height) == (2048, 2048)
    assert binding.managed_service_id == SERVICE_ID
    assert binding.base_url == "http://127.0.0.1:8103/v1"
    assert capacity.load_qwen21_capacity_one_binding(bound, LISTENER) == binding

    # Test doubles, as in test_qwen21_qualification: never hash the real component
    # bundle, and admit with the fake pinned tokenizer.
    monkeypatch.setattr(
        editor_service_module, "qwen21_bundle_from_settings", lambda _paths, _local: object()
    )
    fixture_models = project_root / "models" / "editors" / f"test-q21c1-{uuid.uuid4().hex[:12]}"
    monkeypatch.setattr(
        editor_service_module,
        "qwen21_backend_config_from_settings",
        lambda _root, _bundle, local, **_budgets: qwen_config(
            project_root, name=fixture_models.name, max_output_bytes=local.max_output_bytes
        ),
    )
    monkeypatch.setattr(qwen_editor_module, "_load_pinned_tokenizer", _tokenizer_loader)
    local = bound.settings.editor.local_services[LISTENER]
    # editor-serve binds ``editor.local`` to the selected listener first.
    with pytest.raises(capacity.Qwen21CapacityOneError, match="service binding differs"):
        capacity.qwen21_capacity_one_service_from_settings(
            bound, LISTENER, resource_inventory_probe=_probe
        )
    managed = None
    try:
        managed = capacity.qwen21_capacity_one_service_from_settings(
            q._route_resolved(bound, local), LISTENER, resource_inventory_probe=_probe
        )
        assert managed.capabilities == capabilities
        config = managed.config
        assert (
            config.max_concurrent_requests,
            config.max_batch_size,
            config.max_queue_size,
            config.worker_count,
            config.batch_window_seconds,
        ) == (1, 1, 1, 1, 0)
        assert not managed.model_resident
    finally:
        if managed is not None:
            managed.close(timeout_seconds=5.0)
        shutil.rmtree(fixture_models, ignore_errors=True)

    # Any change to the bound report makes it stale.
    base_path.write_bytes(base_path.read_bytes() + b" ")
    with pytest.raises(capacity.Qwen21CapacityOneError, match="base evidence is invalid"):
        capacity.load_qwen21_capacity_one_binding(bound, LISTENER)


def test_missing_base_evidence_is_refused(project_root: Path, run_dir: str) -> None:
    missing = project_root / run_dir / "base" / q.BASE_REPORT
    bound = _bound(project_root, missing, "0" * 64)
    with pytest.raises(capacity.Qwen21CapacityOneError, match="base evidence is invalid"):
        capacity.load_qwen21_capacity_one_binding(bound, LISTENER)


def _with(local: Any, route: Any = None, *, key: str = LISTENER) -> Any:
    editor = SimpleNamespace(
        local_services={key: local}, services={} if route is None else {key: route}
    )
    return SimpleNamespace(settings=SimpleNamespace(editor=editor))


def test_capacity_one_local_refuses_every_other_listener_shape(project_root: Path) -> None:
    local = _dev(project_root).settings.editor.local_services[LISTENER]
    service = local.service
    assert service is not None
    assert capacity._capacity_one_local(_with(local), LISTENER) is local
    # Test doubles: model_copy skips validation, so each shape reaches the binding's own
    # defence-in-depth check even though the profile schema refuses it first.
    refused = (
        _with(local.model_copy(update={"concurrency_mode": "micro_batch"})),
        _with(local.model_copy(update={"deployment_mode": "external_service"})),
        _with(local.model_copy(update={"backend": "sdxl_inpainting"})),
        _with(local.model_copy(update={"reference_evaluation_enabled": True})),
        _with(local.model_copy(update={"service": None})),
        _with(
            local.model_copy(
                update={"service": service.model_copy(update={"capability_evidence_path": None})}
            )
        ),
        _with(
            local.model_copy(
                update={
                    "service": service.model_copy(
                        update={"concurrency_evidence_path": "./runs/service.json"}
                    )
                }
            )
        ),
        _with(local, SimpleNamespace(protocol="project_editor_v1")),
        _with(local, key="another-listener"),
    )
    for resolved in refused:
        with pytest.raises(capacity.Qwen21CapacityOneError, match="not a capacity-one"):
            capacity._capacity_one_local(resolved, LISTENER)
    micro_batch = _dev(project_root).settings.editor.local_services["qwen-image"]
    with pytest.raises(capacity.Qwen21CapacityOneError, match="not a capacity-one"):
        capacity._capacity_one_local(_with(micro_batch, key=LISTENER), LISTENER)


def _fake_base(**changes: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "evidence_type": "gpu_live",
        "runtime_revision": QWEN21_RUNTIME_REVISION,
        "package_identity": QWEN_IDENTITY,
        "provider_id": QWEN_IDENTITY.provider_id,
        "model_id": QWEN_IDENTITY.model_id,
        "reference_files": (),
        "model_revision": "qwen-image-test-revision",
        "source_width": 2048,
        "source_height": 2048,
    }
    values.update(changes)
    return SimpleNamespace(**values)


@pytest.mark.parametrize(
    ("changes", "reread", "message"),
    [
        ({}, None, None),
        ({"evidence_type": "cpu_contract"}, None, "base evidence differs"),
        ({"runtime_revision": "weellm:another-revision"}, None, "base evidence differs"),
        ({"reference_files": ("reference.png",)}, None, "base evidence differs"),
        # R2 P4a (D3): a report of another package never mints this listener.
        (
            {
                "package_identity": QWEN_IDENTITY.model_copy(
                    update={"package_id": "qwen-image-2.1-another-package-v1"}
                )
            },
            None,
            "base evidence differs",
        ),
        ({}, _fake_base(source_width=1024), "base evidence is invalid"),
    ],
)
def test_base_report_claims_are_checked_before_minting(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, Any],
    reread: Any,
    message: str | None,
) -> None:
    """Test doubles replace the report file and its validator; the claims check is real."""

    dev = _dev(project_root)
    base = _fake_base(**changes)
    monkeypatch.setattr(capacity, "_route_resolved", lambda resolved, _local: resolved)
    monkeypatch.setattr(
        server_module, "_verified_evidence", lambda *_args, **_kwargs: (Path("base.json"), b"{}")
    )
    monkeypatch.setattr(capacity, "validate_qwen21_qualification_report", lambda *_args: base)
    monkeypatch.setattr(
        capacity,
        "Qwen21QualificationReport",
        SimpleNamespace(model_validate_json=lambda _data: base if reread is None else reread),
    )
    if message is None:
        binding = capacity.load_qwen21_capacity_one_binding(dev, LISTENER)
        assert binding.capabilities.model_revision == "qwen-image-test-revision"
        assert binding.capabilities.provider_id == QWEN_IDENTITY.provider_id
        assert binding.capabilities.model_id == QWEN_IDENTITY.model_id
        assert binding.capabilities.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
        return
    with pytest.raises(capacity.Qwen21CapacityOneError, match=message):
        capacity.load_qwen21_capacity_one_binding(dev, LISTENER)


def _cli_args(project_root: Path, route_id: str) -> argparse.Namespace:
    return argparse.Namespace(
        config="configs/dev.yaml", project_root=project_root, route_id=route_id
    )


def test_cli_selects_a_capacity_one_listener_by_its_local_services_key(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The interpreter-prefix gate depends on the checkout layout, not on route selection.
    monkeypatch.setattr(cli, "_require_project_environment", lambda _resolved: None)
    resolved = cli._flux_route_settings(_cli_args(project_root, LISTENER), "qwen_image_2_1")
    local = resolved.settings.editor.local
    assert local == resolved.settings.editor.local_services[LISTENER]
    assert local.concurrency_mode == "capacity_one"
    # A micro-batch Qwen listener still needs its project_editor_v1 route, as before.
    micro_batch = cli._flux_route_settings(_cli_args(project_root, "qwen-image"), "qwen_image_2_1")
    assert micro_batch.settings.editor.local.concurrency_mode == "micro_batch"
    for route_id, backend in (
        (LISTENER, "flux2_klein_native_mask"),
        ("qwen-image-2048-images-edit", "qwen_image_2_1"),
        ("no-such-route", "qwen_image_2_1"),
    ):
        with pytest.raises(ConfigurationError, match="not the requested managed WeeLLM route"):
            cli._flux_route_settings(_cli_args(project_root, route_id), backend)
