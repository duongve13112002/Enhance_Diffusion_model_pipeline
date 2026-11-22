"""CPU-only B3 served authority and verified TLS; all credentials are generated dummy data."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
import yaml
from test_images_edit_endpoint import _alpha_mask
from test_images_edit_qualification import (
    _BOARD,
    ROUTE,
    _in_process_job,
    _plan_inputs,
    _probe,
    _record,
    _served_app,
    _source,
)
from test_images_edit_served_evidence import (
    CAPACITY_ONE_ROUTE,
    FLUX_ROUTE,
    _bind,
    _evidence_payload,
    _report,
    _route,
)
from test_local_editor import capabilities as sdxl_capabilities
from test_loopback_test_security import _profile, _root
from wp12_tls_material import (
    free_port,
    issue_loopback_leaf,
    loopback_server,
    new_authority,
    pem_certificate,
    pem_key,
    write_owned,
)

from image_correction.config import (
    EDIT_EVIDENCE_PROJECTION_CONTEXT,
    LocalEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_service import editor_service_config_from_settings
from image_correction.gpu_lease import slot_gpu_leases_from_settings
from image_correction.images_edit_qualification import (
    ImagesEditQualificationError,
    _call_edit,
    _openai_client,
    _require_plan_security,
    fetch_service_info,
    plan_images_edit_qualification,
    select_served_binding,
)
from image_correction.images_edit_served_evidence import (
    CAPACITY_ONE_REPORT_KIND,
    LOOPBACK_SERVED_SECURITY_SCHEMA,
    MICRO_BATCH_REPORT_KIND,
    REPORT_NAME,
    ServedReportError,
    loopback_served_security_report,
    tls_report_schema_version,
    validate_served_report,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.openai_images_editor import OpenAIImagesEditCapabilityEvidence
from image_correction.paths import ProjectPaths
from image_correction.service_boundary import load_inbound_security, wrap_inbound_app
from tests.config_factories import copy_gguf_package_manifests
from tests.support.qualification import TEST_QUALIFICATION

pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")


@pytest.fixture(autouse=True)
def _package_manifests(tmp_path: Path) -> None:
    """R2 P4a (D3): served checks recompute each listener's package identity from the
    reviewed manifests, which the temporary project root otherwise lacks."""

    copy_gguf_package_manifests(tmp_path)


def _contexts(
    tmp_path: Path,
    project_root: Path,
    *,
    route_id: str = FLUX_ROUTE,
    port: int = 8443,
    host: str = "127.0.0.1",
) -> tuple[Any, Any, str]:
    """Separate run roots and filenames share only the generated CA and outbound key."""

    copy_gguf_package_manifests(tmp_path)
    dev = yaml.safe_load((project_root / "configs/dev.yaml").read_text(encoding="utf-8"))
    source_editor = dev["editor"]
    binding = source_editor["openai_images_routes"][route_id]
    local = next(
        item
        for item in source_editor["local_services"].values()
        if item["base_url"] == binding["base_url"]
    )
    ca = new_authority("B3 qualifier generated CA")
    leaf, private_key = issue_loopback_leaf(ca)
    key = secrets.token_urlsafe(48)
    contexts = []
    for run_id in ("producer-run", "consumer-run"):
        raw = _profile("editor", run_id)
        owned = _root(tmp_path, run_id)
        write_owned(owned, ".secrets/service.key", key.encode())
        write_owned(owned, f".secrets/{run_id}.key", key.encode())
        write_owned(owned, ".secrets/tls.crt", leaf + pem_certificate(ca))
        write_owned(owned, ".secrets/tls.key", pem_key(private_key))
        ca_file = write_owned(tmp_path, f".tmp/public-tls/{run_id}.pem", pem_certificate(ca))
        listener = copy.deepcopy(local)
        listener.update(
            base_url=f"https://{'[::1]' if host == '::1' else host}:{port}/v1",
            tls_ca_bundle_file=ca_file,
        )
        listener["service"].update(
            bind_host=host,
            allow_remote_bind=False,
            proxy_headers_enabled=False,
            port=port,
            inbound_api_key_file=".secrets/service.key",
            tls={
                "mode": "service",
                "certificate_file": ".secrets/tls.crt",
                "private_key_file": ".secrets/tls.key",
                "trusted_proxy_addresses": [],
            },
        )
        current_binding = copy.deepcopy(binding)
        current_binding.update(
            base_url=listener["base_url"],
            tls_ca_bundle_file=ca_file,
            service_api_key_file=f".secrets/{run_id}.key",
            allow_remote_endpoint=False,
        )
        route = copy.deepcopy(source_editor["services"][route_id])
        editor = copy.deepcopy(source_editor)
        editor["local"] = listener
        editor["local_services"] = {"qualified-editor": listener}
        editor["openai_images"] = None
        editor["openai_images_routes"] = {route_id: current_binding}
        editor["services"] = {route_id: route}
        editor["gemini"]["enabled"] = False
        raw["editor"] = editor
        # S2: the drain must cover the transplanted dev listener's end-to-end deadline (the
        # Qwen-Image route serves longer than the base profile's drain); dev's drain covers it.
        raw["scaling"]["drain_deadline_seconds"] = max(
            raw["scaling"]["drain_deadline_seconds"], dev["scaling"]["drain_deadline_seconds"]
        )
        contexts.append(resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path))
    return contexts[0], contexts[1], key


def _bound_report(
    tmp_path: Path, producer: Any, *, route_id: str = FLUX_ROUTE, marked: bool = True
) -> tuple:
    editor = producer.settings.editor
    binding, listener = _route(editor, route_id)
    payload = _evidence_payload(binding, listener)
    # The B3 qualifier marks the evidence it publishes with the security schema it binds.
    if marked:
        payload["loopback_test_security_schema"] = LOOPBACK_SERVED_SECURITY_SCHEMA
    if binding.qwen_prompt_contract is not None:
        # R3-A1: a Qwen route binds v7 evidence, which also records the route's image
        # tag style; v6 now names only the V06 prompt contract.
        payload["evidence_revision"] = "openai_images_edit_probe_v7"
        payload["prompt_projection"] = binding.prompt_projection
        payload["reference_tag_style"] = binding.reference_tag_style
        payload["qwen_prompt_contract"] = binding.qwen_prompt_contract.model_dump(mode="json")
    kind = CAPACITY_ONE_REPORT_KIND if route_id == CAPACITY_ONE_ROUTE else MICRO_BATCH_REPORT_KIND
    report = _report(editor, payload, route_id=route_id, kind=kind, project_root=tmp_path)
    report.update(
        schema_version=tls_report_schema_version(kind.schema_version),
        credential_loaded=True,
        cloud_called=False,
        loopback_test_security=loopback_served_security_report(producer, binding, listener),
    )
    directory = tmp_path / "runs" / "report"
    directory.mkdir(parents=True)
    path, evidence = _bind(directory, report, payload)
    path.write_text(evidence.model_dump_json(), encoding="utf-8")
    return report, payload, path, evidence


def _validate(consumer: Any, path: Path, evidence: Any, *, route_id: str = FLUX_ROUTE) -> dict:
    editor = consumer.settings.editor
    binding = editor.openai_images_for_route(route_id)
    listener = editor.local_services.get("qualified-editor") or _route(editor, route_id)[1]
    return validate_served_report(
        project_paths=consumer.project_paths,
        evidence_path=path,
        evidence=evidence,
        editor=editor,
        service_id=route_id,
        binding=binding,
        listener=listener,
        credential_context=consumer,
        qualification=TEST_QUALIFICATION,
    )


@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
def test_separate_run_ids_and_security_filenames_match(
    tmp_path: Path, project_root: Path, route_id: str
) -> None:
    producer, consumer, key = _contexts(tmp_path, project_root, route_id=route_id)
    report, _, path, evidence = _bound_report(tmp_path, producer, route_id=route_id)
    before = path.with_name(REPORT_NAME).read_bytes()
    assert producer.service_credential_root != consumer.service_credential_root
    assert _validate(consumer, path, evidence, route_id=route_id) == report
    assert path.with_name(REPORT_NAME).read_bytes() == before
    security = json.dumps(report["loopback_test_security"])
    assert key not in security and str(tmp_path) not in security and "run" not in security


@pytest.mark.parametrize("changed", ["ca", "key"])
def test_different_consumer_ca_or_key_is_refused(
    tmp_path: Path, project_root: Path, changed: str
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    if changed == "ca":
        write_owned(
            tmp_path, binding.tls_ca_bundle_file, pem_certificate(new_authority("other CA"))
        )
        message = "ca_certificates_sha256"
    else:
        write_owned(
            consumer.service_credential_root,
            binding.service_api_key_file,
            secrets.token_urlsafe(48).encode(),
        )
        message = "service_key_sha256"
    with pytest.raises(ServedReportError, match=message):
        _validate(consumer, path, evidence)


def test_ca_certificate_set_identity_ignores_pem_order(tmp_path: Path, project_root: Path) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    producer_binding, _ = _route(producer.settings.editor, FLUX_ROUTE)
    consumer_binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    original = (tmp_path / producer_binding.tls_ca_bundle_file).read_bytes()
    other = pem_certificate(new_authority("additional generated CA"))
    write_owned(tmp_path, producer_binding.tls_ca_bundle_file, original + other)
    write_owned(tmp_path, consumer_binding.tls_ca_bundle_file, other + b"\n" + original)
    report, _, path, evidence = _bound_report(tmp_path, producer)
    assert len(report["loopback_test_security"]["producer"]["ca_certificates_sha256"]) == 2
    assert _validate(consumer, path, evidence) == report


def test_normal_schema_and_report_bytes_remain_unchanged(
    tmp_path: Path, project_root: Path
) -> None:
    normal = dataclasses.replace(
        load_runtime_settings("configs/dev.yaml", project_root),
        project_paths=ProjectPaths(tmp_path),
    )
    binding, listener = _route(normal.settings.editor, FLUX_ROUTE)
    payload = _evidence_payload(binding, listener)
    report = _report(normal.settings.editor, payload, project_root=tmp_path)
    assert report["schema_version"] == "images_edit_served_qualification_v9"
    assert CAPACITY_ONE_REPORT_KIND.schema_version == "images_edit_capacity_one_qualification_v6"
    encoded = json.dumps(report, indent=3).encode() + b"\n\n"
    path, evidence = _bind(tmp_path, encoded, payload)
    assert _validate(normal, path, evidence) == report
    assert path.with_name(REPORT_NAME).read_bytes() == encoded
    assert hashlib.sha256(encoded).hexdigest() == evidence.report_sha256


@pytest.mark.parametrize("field", ["credential_loaded", "cloud_called"])
def test_false_credential_provenance_is_refused(
    tmp_path: Path, project_root: Path, field: str
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, payload, path, _ = _bound_report(tmp_path, producer)
    report[field] = not report[field]
    path, evidence = _bind(path.parent, report, payload)
    with pytest.raises(ServedReportError, match="credential provenance"):
        _validate(consumer, path, evidence)


@pytest.mark.parametrize("change", ["key", "ca", "missing_key", "transport"])
def test_test_plan_refuses_invalid_security_before_starting_a_process(
    tmp_path: Path, project_root: Path, change: str
) -> None:
    producer, _, _ = _contexts(tmp_path, project_root, route_id=ROUTE)
    binding, _listener = select_served_binding(producer.settings, ROUTE)
    write_owned(tmp_path, "runs/source.png", _source())
    if change == "key":
        write_owned(producer.service_credential_root, binding.service_api_key_file, b"short")
    elif change == "missing_key":
        (producer.service_credential_root / binding.service_api_key_file).unlink()
    elif change == "ca":
        write_owned(tmp_path, binding.tls_ca_bundle_file, b"invalid CA material")
    else:
        editor = producer.settings.editor
        changed = binding.model_copy(update={"base_url": "http://127.0.0.1:8443/v1"})
        producer = dataclasses.replace(
            producer,
            settings=producer.settings.model_copy(
                update={
                    "editor": editor.model_copy(update={"openai_images_routes": {ROUTE: changed}})
                }
            ),
        )
    with pytest.raises((ServedReportError, ImagesEditQualificationError)):
        plan_images_edit_qualification(
            producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
        )


@pytest.mark.parametrize("role", ["producer", "consumer"])
@pytest.mark.parametrize(
    "field",
    [
        "mode",
        "service_id",
        "base_url",
        "ca_certificates_sha256",
        "service_key_sha256",
    ],
)
def test_every_identity_comparison_refuses_rehashed_tampering(
    tmp_path: Path, project_root: Path, role: str, field: str
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, payload, path, _ = _bound_report(tmp_path, producer)
    report["loopback_test_security"][role][field] = (
        ["0" * 64] if field.startswith("ca_") else "wrong"
    )
    path, evidence = _bind(path.parent, report, payload)
    with pytest.raises(ServedReportError, match=f"{role} {field}"):
        _validate(consumer, path, evidence)


def test_report_bytes_and_security_schema_fail_closed(tmp_path: Path, project_root: Path) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, payload, path, evidence = _bound_report(tmp_path, producer)
    path.with_name(REPORT_NAME).write_bytes(path.with_name(REPORT_NAME).read_bytes() + b" ")
    with pytest.raises(ServedReportError, match="not the report"):
        _validate(consumer, path, evidence)
    for name, value in (("schema_version", "old"), ("unexpected", "field")):
        changed = copy.deepcopy(report)
        changed["loopback_test_security"][name] = value
        path, bound = _bind(path.parent, changed, payload)
        with pytest.raises(ServedReportError, match="security schema"):
            _validate(consumer, path, bound)


def test_test_and_normal_reports_never_cross_modes(tmp_path: Path, project_root: Path) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, payload, path, evidence = _bound_report(tmp_path, producer)
    normal = dataclasses.replace(
        consumer, settings=consumer.settings.model_copy(update={"loopback_test_security": None})
    )
    with pytest.raises(ServedReportError, match="not configured"):
        _validate(normal, path, evidence)
    report.pop("loopback_test_security")
    report["schema_version"] = MICRO_BATCH_REPORT_KIND.schema_version
    path, evidence = _bind(path.parent, report, payload)
    with pytest.raises(ServedReportError, match="TLS/key-aware report schema"):
        _validate(consumer, path, evidence)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8443/v1", "https://remote.example:8443/v1"])
def test_plaintext_or_remote_test_hop_is_refused(
    tmp_path: Path, project_root: Path, url: str
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    editor = consumer.settings.editor
    binding = editor.openai_images_routes[FLUX_ROUTE].model_copy(update={"base_url": url})
    changed = dataclasses.replace(
        consumer,
        settings=consumer.settings.model_copy(
            update={
                "editor": editor.model_copy(update={"openai_images_routes": {FLUX_ROUTE: binding}})
            }
        ),
    )
    # Direct construction cannot bypass the evidence-side transport invariant.
    with pytest.raises(ServedReportError, match="loopback HTTPS"):
        _validate(changed, path, evidence)


def test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info(
    tmp_path: Path, project_root: Path
) -> None:
    import image_correction.images_edit_qualification as driver

    producer, _, key = _contexts(tmp_path, project_root, route_id=ROUTE)
    binding, listener = select_served_binding(producer.settings, ROUTE)
    security = load_inbound_security(
        producer.project_paths,
        inbound_api_key_file=listener.service.inbound_api_key_file,
        tls=listener.service.tls,
        credential_context=producer,
    )
    record = _record()
    app, managed = _served_app(record, window=0.01, authorization_value=key)
    try:
        with loopback_server(
            wrap_inbound_app(app, security, bearer=False), **security.uvicorn_kwargs()
        ) as url:
            probe = _probe(
                url, api_key=key, tls_ca_bundle=(tmp_path / binding.tls_ca_bundle_file).resolve()
            )
            assert key not in repr(probe)
            assert "capabilities" in fetch_service_info(f"{url}/v1", 5, probe=probe)
            client = _openai_client(probe)
            try:
                status, _, candidate, _ = _call_edit(
                    client,
                    probe,
                    model=probe.model,
                    mask=_alpha_mask(
                        (probe.width, probe.height), editable_box=(0, 0, probe.width, probe.height)
                    ),
                    prompt=probe.prompt,
                    extension={"seed": probe.seed},
                )
                assert status == 200 and candidate is not None
            finally:
                client.close()
            wrong_key = dataclasses.replace(probe, api_key=secrets.token_urlsafe(48))
            with pytest.raises(httpx.TransportError) as refused:
                fetch_service_info(f"{url}/v1", 5, probe=wrong_key)
            # The boundary refuses an error status with a fixed message and no response object.
            assert str(refused.value) == "the endpoint answered HTTP 401"
            assert refused.value.__cause__ is None and refused.value.__context__ is None
            ca_path = write_owned(
                tmp_path,
                ".tmp/public-tls/untrusted.pem",
                pem_certificate(new_authority("untrusted")),
            )
            with pytest.raises(httpx.ConnectError) as refused_info:
                fetch_service_info(
                    f"{url}/v1",
                    5,
                    probe=dataclasses.replace(probe, tls_ca_bundle=(tmp_path / ca_path).resolve()),
                )
            # The owned keyed transport reports verification failure as fixed text only.
            assert str(refused_info.value) == driver._TLS_VERIFICATION_FAILED
            assert refused_info.value.__cause__ is None
            assert refused_info.value.__context__ is None
            untrusted = dataclasses.replace(probe, tls_ca_bundle=(tmp_path / ca_path).resolve())
            with _openai_client(untrusted) as untrusted_client:
                with pytest.raises(openai.APIConnectionError) as refused_sdk:
                    _call_edit(
                        untrusted_client,
                        untrusted,
                        model=probe.model,
                        mask=_alpha_mask((probe.width, probe.height)),
                        extension={},
                    )
                cause = refused_sdk.value.__cause__
                assert cause is not None
                assert str(cause) == driver._TLS_VERIFICATION_FAILED
                assert cause.__cause__ is None and cause.__context__ is None
    finally:
        managed.close()


def test_qualifier_plan_loads_overrides_and_rejects_changed_credentials(
    tmp_path: Path, project_root: Path
) -> None:
    producer, _, key = _contexts(tmp_path, project_root, route_id=ROUTE, port=free_port())
    write_owned(tmp_path, "runs/source.png", _source())
    plan = plan_images_edit_qualification(
        producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
    )
    assert (
        hashlib.sha256(plan.probe.api_key.encode()).digest()
        == hashlib.sha256(key.encode()).digest()
    )
    assert _require_plan_security(producer, plan) == plan.security_report
    write_owned(
        producer.service_credential_root, ".secrets/service.key", secrets.token_urlsafe(48).encode()
    )
    with pytest.raises(ServedReportError, match="producer and consumer"):
        _require_plan_security(producer, plan)


@pytest.mark.skipif(sys.platform != "win32", reason="owned runner is Windows-only")
def test_tls_runner_publishes_fresh_report_consumed_by_another_run(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CPU mock_contract: real keyed HTTPS and publication, fake backend/process/GPU probes."""

    import image_correction.images_edit_qualification as driver

    producer, consumer, key = _contexts(tmp_path, project_root, route_id=ROUTE, port=free_port())
    write_owned(tmp_path, "runs/source.png", _source())
    write_owned(
        tmp_path,
        "configs/test.yaml",
        yaml.safe_dump(producer.settings.model_dump(mode="json")).encode(),
    )
    plan = plan_images_edit_qualification(
        producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
    )
    plan = dataclasses.replace(
        plan,
        readiness_timeout_seconds=10,
        teardown_timeout_seconds=8,
        probe=dataclasses.replace(plan.probe, settle_timeout_seconds=5),
    )
    security = load_inbound_security(
        producer.project_paths,
        inbound_api_key_file=plan.local.service.inbound_api_key_file,
        tls=plan.local.service.tls,
        credential_context=producer,
    )
    job = _in_process_job(
        plan.port,
        serve=True,
        security=security,
        app={
            "service_config": editor_service_config_from_settings(
                producer, capabilities=sdxl_capabilities()
            ),
            "gpu_leases": slot_gpu_leases_from_settings(
                producer.project_paths,
                plan.local.gpu_sharing,
                gpu_ids=plan.local.gpu_ids,
                worker_count=1,
            ),
        },
    )
    monkeypatch.setattr(driver, "WindowsJob", job)
    for name in ("_verify_configured_snapshot", "_backend_config", "_process_config"):
        monkeypatch.setattr(driver, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [dict(_BOARD)])
    summary = driver.run_images_edit_qualification(
        producer, plan, config_path=Path("configs/test.yaml")
    )
    assert summary["status"] == "passed"
    report_file = tmp_path / summary["report"]
    encoded = report_file.read_bytes()
    assert key.encode() not in encoded
    report = json.loads(encoded)
    assert report["schema_version"] == tls_report_schema_version(
        MICRO_BATCH_REPORT_KIND.schema_version
    )
    assert report["credential_loaded"] is True
    evidence_file = tmp_path / summary["evidence"]
    evidence = OpenAIImagesEditCapabilityEvidence.model_validate_json(evidence_file.read_bytes())
    # The runner marks the evidence it publishes, so a consumer decides its mode from it.
    published = json.loads(evidence_file.read_bytes())
    assert published["loopback_test_security_schema"] == LOOPBACK_SERVED_SECURITY_SCHEMA
    assert _validate(consumer, evidence_file, evidence, route_id=ROUTE) == report
    assert report_file.read_bytes() == encoded


@pytest.mark.parametrize(
    "field",
    [
        "mode",
        "service_id",
        "base_url",
        "ca_certificates_sha256",
        "service_key_sha256",
    ],
)
def test_copied_source_dropping_each_identity_comparison_is_killed(
    tmp_path: Path, project_root: Path, field: str
) -> None:
    """Run the actual per-role regression against copied application source, then mutate it."""

    destination = tmp_path / "copy" / "src" / "image_correction"
    shutil.copytree(
        project_root / "src/image_correction",
        destination,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    copy_src = destination.parent
    for filename in ("requirements-editor.txt", "requirements-flux-private-eval.txt"):
        shutil.copyfile(project_root / filename, copy_src.parent / filename)
    environment = os.environ.copy()
    environment.update(PYTHONPATH=str(copy_src), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    script = """
import pathlib, sys, pytest
import image_correction.images_edit_served_evidence as module
assert pathlib.Path(module.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve())
raise SystemExit(pytest.main(['-p', 'no:cacheprovider', '-o', 'pythonpath=' + sys.argv[1],
    '--basetemp=' + sys.argv[2], sys.argv[3], '-k', sys.argv[4], '-q', '--tb=no']))
"""
    argv = [
        sys.executable,
        "-c",
        script,
        str(copy_src),
        str(tmp_path / "child-tmp"),
        str(Path(__file__)),
        f"every_identity_comparison and {field}",
    ]

    def run() -> subprocess.CompletedProcess:
        return subprocess.run(
            argv,
            cwd=project_root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    control = run()
    assert control.returncode == 0, control.stdout + control.stderr
    source_file = destination / "images_edit_served_evidence.py"
    source = source_file.read_text(encoding="utf-8")
    old = "if recorded[name] != value:"
    assert source.count(old) == 1
    source_file.write_text(
        source.replace(old, f'if name != "{field}" and recorded[name] != value:'), encoding="utf-8"
    )
    mutant = run()
    assert mutant.returncode == 1, mutant.stdout + mutant.stderr
    assert "2 failed" in mutant.stdout


@pytest.mark.parametrize("field", ["tls_ca_bundle", "api_key", "base_url", "service_base_url"])
def test_plan_refuses_tampered_transport_before_execution(
    tmp_path: Path, project_root: Path, field: str
) -> None:
    producer, _, _ = _contexts(tmp_path, project_root, route_id=ROUTE, port=free_port())
    write_owned(tmp_path, "runs/source.png", _source())
    plan = plan_images_edit_qualification(
        producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
    )
    value = {
        "tls_ca_bundle": None,
        "api_key": secrets.token_urlsafe(48),
        "base_url": "http://127.0.0.1:8443/v1",
        "service_base_url": "http://127.0.0.1:8443/v1",
    }[field]
    changed = (
        dataclasses.replace(plan, service_base_url=value)
        if field == "service_base_url"
        else dataclasses.replace(plan, probe=dataclasses.replace(plan.probe, **{field: value}))
    )
    with pytest.raises(ImagesEditQualificationError, match="transport differs"):
        _require_plan_security(producer, changed)


def test_service_info_refuses_plaintext_before_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("plaintext service-info reached the HTTP transport")

    monkeypatch.setattr(httpx, "Client", forbidden)
    probe = _probe("https://127.0.0.1:8443", tls_ca_bundle=tmp_path / "dummy.pem")
    with pytest.raises(ImagesEditQualificationError, match="requires HTTPS"):
        fetch_service_info("http://127.0.0.1:8443/v1", 1, probe=probe)


def test_ca_identity_rejects_non_ca_certificate(tmp_path: Path, project_root: Path) -> None:
    """A self-signed CA:FALSE certificate must never disappear from trust identity."""

    # Reuse the review's certificate construction as test-owned data, not its assertion.
    import datetime as dt
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    from wp12_tls_material import Authority

    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "non-CA loopback trust")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    bundle = tmp_path / binding.tls_ca_bundle_file
    bundle.write_bytes(bundle.read_bytes() + pem_certificate(Authority(certificate, key)))
    with pytest.raises(ServedReportError, match="uncounted certificates"):
        _validate(consumer, path, evidence)


def test_ca_identity_ignores_pem_rewrapping(tmp_path: Path, project_root: Path) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    bundle = tmp_path / binding.tls_ca_bundle_file
    pem = bundle.read_text(encoding="ascii")
    der = ssl.PEM_cert_to_DER_cert(pem)
    import base64

    encoded = base64.b64encode(der).decode("ascii")
    bundle.write_text(
        "-----BEGIN CERTIFICATE-----\n"
        + "\n".join(encoded[index : index + 32] for index in range(0, len(encoded), 32))
        + "\n-----END CERTIFICATE-----\n",
        encoding="ascii",
    )
    assert _validate(consumer, path, evidence) == report


def test_ipv6_port_probes_use_configured_loopback_host() -> None:
    from image_correction.images_edit_qualification import (
        _probe_port,
        port_is_free,
        wait_for_port_release,
    )

    listener = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        listener.bind(("::1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert not port_is_free(port, 1, host="::1")
        # The probe must reach the IPv6 listener itself, not a hard-coded IPv4 loopback.
        assert _probe_port(port, 5, host="::1") == "accepted"
        assert wait_for_port_release(port, 0.1, 0.02, host="::1")[0] is False
    finally:
        listener.close()
    released, _, last = wait_for_port_release(port, 5, 0.02, host="::1")
    assert released and last == "refused"


@pytest.mark.skipif(sys.platform != "win32", reason="owned runner is Windows-only")
def test_ipv6_runner_probes_configured_host_on_preflight_and_teardown(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.images_edit_qualification as driver

    producer, _, _ = _contexts(tmp_path, project_root, route_id=ROUTE, host="::1")
    write_owned(tmp_path, "runs/source.png", _source())
    write_owned(
        tmp_path,
        "configs/test.yaml",
        yaml.safe_dump(producer.settings.model_dump(mode="json")).encode(),
    )
    plan = plan_images_edit_qualification(
        producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
    )
    job = _in_process_job(plan.port, serve=False)
    hosts = []

    def probe_port(port: int, timeout: float, *, host: str) -> str:
        hosts.append(host)
        return "refused"

    monkeypatch.setattr(driver, "_probe_port", probe_port)
    monkeypatch.setattr(driver, "WindowsJob", job)
    for name in ("_verify_configured_snapshot", "_backend_config", "_process_config"):
        monkeypatch.setattr(driver, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [dict(_BOARD)])
    with pytest.raises(ImagesEditQualificationError, match="qualification failed"):
        driver.run_images_edit_qualification(producer, plan, config_path=Path("configs/test.yaml"))
    assert hosts == ["::1", "::1"]
    failure = json.loads((plan.output_directory / driver.FAILURE_NAME).read_bytes())
    assert failure["endpoint_gone"] is True
    assert failure["process_reaped"] is True and failure["process_tree_reaped"] is True


def _correction_consumer(
    tmp_path: Path, consumer: Any, path: Path, *, route_id: str, normal: bool = False
) -> Any:
    """A real external-only correction profile, with this run's own outbound key/CA."""

    raw = _profile("correction", "consumer-run")
    if normal:
        # The same external profile outside test mode: canonical secret root, no B3 identity.
        raw.pop("loopback_test_security")
        owned_key = tmp_path / ".tmp/consumer-run/.secrets/consumer-run.key"
        write_owned(tmp_path, ".secrets/consumer-run.key", owned_key.read_bytes())
    source = consumer.settings.editor.model_dump(mode="json")
    binding = source["openai_images_routes"][route_id]
    binding.update(
        capability_evidence_path=path.relative_to(tmp_path).as_posix(),
        capability_evidence_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    source.update(local=None, local_services={})
    source["services"][route_id]["backend"] = "external"
    source["services"][route_id]["resource_domain"] = "remote-editor"
    # The correction policy already names this route's preservation/technical profile.
    old_route = next(iter(raw["editor"]["services"]))
    correction = raw["correction"]
    if binding["max_concurrent_requests"] == 1:
        # Existing policy forbids ordering capacity-one routes. Keep one unrelated
        # eligible route; the sentinel stops after the diagnostic report preflight.
        source["services"][old_route] = raw["editor"]["services"][old_route]
        source["openai_images_routes"][old_route] = raw["editor"]["openai_images_routes"][old_route]
        unrelated = source["openai_images_routes"][old_route]
        if unrelated["base_url"] == binding["base_url"]:
            # Decision 271: one OpenAI Images endpoint serves one model identity, so the
            # unrelated route needs its own endpoint.
            unrelated["base_url"] = unrelated["base_url"].replace(":8443/", ":8444/")
    else:
        correction["candidate_policy"]["ordered_service_ids"] = [route_id]
    for field in ("preservation", "technical_verification"):
        if field in correction:
            correction[field] = {**correction[field], route_id: correction[field][old_route]}
    if correction.get("edit_batching") is not None:
        # Decision 301d: every verified route has its own edit-batching maximum.
        batching = correction["edit_batching"]["max_edits_per_request_by_route"]
        batching[route_id] = batching[old_route]
    raw["editor"] = source
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


@pytest.mark.skipif(sys.platform != "win32", reason="owned runner is Windows-only")
@pytest.mark.parametrize("concurrent", [False, True])
def test_reflected_token_never_enters_failure_exception_logs_or_artifact(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    concurrent: bool,
) -> None:
    """Real SDK error parsing and shared runner publication with owned CPU doubles."""

    import traceback

    import image_correction.images_edit_qualification as driver

    producer, _, key = _contexts(tmp_path, project_root, route_id=ROUTE, port=free_port())
    write_owned(tmp_path, "runs/source.png", _source())
    write_owned(
        tmp_path,
        "configs/test.yaml",
        yaml.safe_dump(producer.settings.model_dump(mode="json")).encode(),
    )
    plan = plan_images_edit_qualification(
        producer, **_plan_inputs(hashlib.sha256(_source()).hexdigest())
    )
    plan = dataclasses.replace(
        plan,
        readiness_timeout_seconds=10,
        teardown_timeout_seconds=8,
        probe=dataclasses.replace(plan.probe, settle_timeout_seconds=5),
    )
    security = load_inbound_security(
        producer.project_paths,
        inbound_api_key_file=plan.local.service.inbound_api_key_file,
        tls=plan.local.service.tls,
        credential_context=producer,
    )
    job = _in_process_job(
        plan.port,
        serve=True,
        security=security,
        app={
            "service_config": editor_service_config_from_settings(
                producer, capabilities=sdxl_capabilities()
            ),
            "gpu_leases": slot_gpu_leases_from_settings(
                producer.project_paths,
                plan.local.gpu_sharing,
                gpu_ids=plan.local.gpu_ids,
                worker_count=1,
            ),
        },
    )
    monkeypatch.setattr(driver, "WindowsJob", job)
    for name in ("_verify_configured_snapshot", "_backend_config", "_process_config"):
        monkeypatch.setattr(driver, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [dict(_BOARD)])
    real_call, real_round = driver._call_edit, driver._concurrent_round
    in_round = False
    observed = []

    def reflected_error(client: Any, probe: Any, **kwargs: Any) -> Any:
        if concurrent and not in_round:
            return real_call(client, probe, **kwargs)
        if not concurrent:
            outcome = real_call(client, probe, **kwargs)
            if outcome[0] != 200:
                return outcome

        def transport(request: httpx.Request) -> httpx.Response:
            reflected = request.headers["authorization"].removeprefix("Bearer ")
            assert reflected == key
            return httpx.Response(
                503, json={"error": {"message": reflected, "code": reflected}}, request=request
            )

        with openai.OpenAI(
            api_key=probe.api_key,
            base_url=probe.base_url,
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(transport), trust_env=False),
        ) as reflected:
            outcome = real_call(reflected, probe, **kwargs)
        observed.append(outcome[1])
        return outcome

    def failing_round(*args: Any, **kwargs: Any) -> Any:
        nonlocal in_round
        in_round = True
        try:
            return real_round(*args, **kwargs)
        finally:
            in_round = False

    monkeypatch.setattr(driver, "_call_edit", reflected_error)
    monkeypatch.setattr(driver, "_concurrent_round", failing_round)
    # The pool library's DEBUG tracing is refused for a keyed run, so the SDK and client loggers
    # are raised individually instead of the root logger.
    for name in ("openai", "httpx", "httpx2"):
        caplog.set_level(logging.DEBUG, logger=name)
    with pytest.raises(ImagesEditQualificationError, match="qualification failed") as refused:
        driver.run_images_edit_qualification(producer, plan, config_path=Path("configs/test.yaml"))
    assert observed == ["unrecognized_error_code"] * (plan.probe.concurrency if concurrent else 1)
    rendered = "".join(traceback.format_exception(refused.value))
    assert key not in rendered
    assert key not in caplog.text
    assert all(key not in repr(record.__dict__) for record in caplog.records)
    for artifact in plan.output_directory.iterdir():
        if artifact.is_file():
            assert key.encode() not in artifact.read_bytes()
    failure = json.loads((plan.output_directory / driver.FAILURE_NAME).read_bytes())
    assert failure["schema_version"] == tls_report_schema_version(
        driver.MICRO_BATCH_MODE.schema_version
    )
    assert "unrecognized_error_code" in failure["error_reason"]
    assert ("concurrent" in failure["error_reason"]) == concurrent
    assert all(
        failure[name] is True
        for name in ("process_reaped", "process_tree_reaped", "endpoint_gone", "resource_returned")
    )
    assert not (plan.output_directory / REPORT_NAME).exists()
    assert len(job.spawned) == 1
    assert key not in json.dumps(job.spawned[0], default=str)


REFUSAL_CAUSES: dict[str, str] = {
    "missing": "it is missing, too large or not the report the evidence binds",
    "normal": "test mode requires a TLS/key-aware report schema",
    "ca": "its test producer ca_certificates_sha256 differs from the profile",
    "key": "its test producer service_key_sha256 differs from the profile",
    "mode": "its test producer mode differs from the profile",
    "service_id": "its test producer service_id differs from the profile",
    "base_url": "its test producer base_url differs from the profile",
    "invalid_listener": "its recorded listener settings are invalid",
}


@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
@pytest.mark.parametrize(
    "change",
    [None, "missing", "normal", "ca", "key", "mode", "service_id", "base_url", "invalid_listener"],
)
def test_correction_serve_composition_enforces_b3_report(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    route_id: str,
    change: str | None,
) -> None:
    """Exercise the real correction-serve composition; no direct validator invocation."""

    from image_correction import correction_production as production

    producer, consumer, _ = _contexts(tmp_path, project_root, route_id=route_id)
    report, payload, path, _ = _bound_report(tmp_path, producer, route_id=route_id)
    if change == "normal":
        report.pop("loopback_test_security")
        report["schema_version"] = (
            CAPACITY_ONE_REPORT_KIND if route_id == CAPACITY_ONE_ROUTE else MICRO_BATCH_REPORT_KIND
        ).schema_version
    elif change in {"mode", "service_id", "base_url"}:
        report["loopback_test_security"]["producer"][change] = "wrong"
    elif change == "invalid_listener":
        report["listener"]["service"]["unexpected"] = True
    path, bound = _bind(path.parent, report, payload)
    path.write_text(bound.model_dump_json(), encoding="utf-8")
    resolved = _correction_consumer(tmp_path, consumer, path, route_id=route_id)
    if change == "missing":
        path.with_name(REPORT_NAME).unlink()
    elif change == "ca":
        binding = resolved.settings.editor.openai_images_routes[route_id]
        write_owned(
            tmp_path, binding.tls_ca_bundle_file, pem_certificate(new_authority("other CA"))
        )
    elif change == "key":
        binding = resolved.settings.editor.openai_images_routes[route_id]
        write_owned(
            resolved.service_credential_root,
            binding.service_api_key_file,
            secrets.token_urlsafe(48).encode(),
        )
    calls = []

    # No model/artifact operation is reached. On success stop after all route evidence
    # has been composed, before unrelated correction runtime dependencies are built.
    class ComposedError(Exception):
        pass

    def composed(*args: Any, **kwargs: Any) -> Any:
        calls.append(True)
        raise ComposedError

    monkeypatch.setattr(production, "_openai_images_token_counter", composed)
    if route_id == CAPACITY_ONE_ROUTE:
        real_config = production.openai_images_config_from_settings

        def diagnostic_config(*args: Any, **kwargs: Any) -> Any:
            config = real_config(*args, **kwargs)
            composed(config)

        monkeypatch.setattr(production, "openai_images_config_from_settings", diagnostic_config)
    if change is None:
        with pytest.raises(ComposedError):
            production.serve_correction_jobs(
                resolved, run_server=lambda *a, **kw: pytest.fail("server started")
            )
        assert calls == [True]
    else:
        with pytest.raises(
            production.CorrectionProductionError, match="evidence is unavailable or invalid"
        ) as refused:
            production.serve_correction_jobs(
                resolved, run_server=lambda *a, **kw: pytest.fail("server started")
            )
        assert not calls
        # A blanket refusal must not pass: each change names its own cause.
        assert REFUSAL_CAUSES[change] in str(refused.value.__cause__)


@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
def test_normal_external_consumer_refuses_unchanged_b3_evidence(
    tmp_path: Path, project_root: Path, route_id: str
) -> None:
    """Unchanged B3 report-bound evidence never composes in a normal external profile."""

    from image_correction.external_openai_services import (
        ExternalServiceConfigurationError,
        openai_images_config_from_settings,
    )

    producer, consumer, _ = _contexts(tmp_path, project_root, route_id=route_id)
    _, _, path, _ = _bound_report(tmp_path, producer, route_id=route_id)
    normal = _correction_consumer(tmp_path, consumer, path, route_id=route_id, normal=True)
    assert normal.settings.loopback_test_security is None
    with pytest.raises(ExternalServiceConfigurationError, match="crosses test and normal modes"):
        openai_images_config_from_settings(normal, route_id)


def test_normal_external_serve_composition_refuses_b3_evidence(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import correction_production as production

    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, _ = _bound_report(tmp_path, producer)
    normal = _correction_consumer(tmp_path, consumer, path, route_id=FLUX_ROUTE, normal=True)
    # Inbound TLS and key files of the correction listener are unrelated to this refusal.
    monkeypatch.setattr(production, "load_inbound_security", lambda *a, **kw: object())
    with pytest.raises(
        production.CorrectionProductionError, match="evidence is unavailable or invalid"
    ) as refused:
        production.serve_correction_jobs(
            normal, run_server=lambda *a, **kw: pytest.fail("server started")
        )
    assert "crosses test and normal modes" in str(refused.value.__cause__)


@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
def test_b3_consumer_refuses_unmarked_normal_evidence_through_composition(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, route_id: str
) -> None:
    from image_correction import correction_production as production

    producer, consumer, _ = _contexts(tmp_path, project_root, route_id=route_id)
    _, _, path, _ = _bound_report(tmp_path, producer, route_id=route_id, marked=False)
    resolved = _correction_consumer(tmp_path, consumer, path, route_id=route_id)
    monkeypatch.setattr(
        production, "_openai_images_token_counter", lambda *a, **kw: pytest.fail("composed")
    )
    with pytest.raises(
        production.CorrectionProductionError, match="evidence is unavailable or invalid"
    ) as refused:
        production.serve_correction_jobs(
            resolved, run_server=lambda *a, **kw: pytest.fail("server started")
        )
    assert "crosses test and normal modes" in str(refused.value.__cause__)


@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
def test_marked_evidence_composes_in_test_mode_and_unmarked_in_normal_mode(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    route_id: str,
) -> None:
    """Positive controls: each mode still accepts its own evidence."""

    from image_correction.external_openai_services import openai_images_config_from_settings

    producer, consumer, _ = _contexts(tmp_path, project_root, route_id=route_id)
    _, _, path, _ = _bound_report(tmp_path, producer, route_id=route_id)
    resolved = _correction_consumer(tmp_path, consumer, path, route_id=route_id)
    assert openai_images_config_from_settings(resolved, route_id).endpoint_route
    # The unmarked twin is a separate evidence file under the same producer.
    other_producer, other_consumer, _ = _contexts(
        tmp_path / "normal", project_root, route_id=route_id
    )
    _, _, other_path, _ = _bound_report(
        tmp_path / "normal", other_producer, route_id=route_id, marked=False
    )
    normal = _correction_consumer(
        tmp_path / "normal", other_consumer, other_path, route_id=route_id, normal=True
    )
    assert openai_images_config_from_settings(normal, route_id).endpoint_route


def test_evidence_security_mode_covers_every_combination(
    tmp_path: Path, project_root: Path
) -> None:
    from image_correction.images_edit_served_evidence import require_evidence_security_mode

    producer, _, _ = _contexts(tmp_path, project_root)
    _, _, _, marked = _bound_report(tmp_path, producer)
    unmarked = marked.model_copy(update={"loopback_test_security_schema": None})
    unknown = marked.model_copy(update={"loopback_test_security_schema": "other_schema_v9"})
    require_evidence_security_mode(marked, test_mode=True)
    require_evidence_security_mode(unmarked, test_mode=False)
    with pytest.raises(ServedReportError, match="not normal evidence"):
        require_evidence_security_mode(marked, test_mode=False)
    with pytest.raises(ServedReportError, match="not loopback test evidence"):
        require_evidence_security_mode(unmarked, test_mode=True)
    for test_mode in (True, False):
        with pytest.raises(ServedReportError, match="unknown test security schema"):
            require_evidence_security_mode(unknown, test_mode=test_mode)


def test_marked_evidence_inside_a_normal_served_report_validation_is_refused(
    tmp_path: Path, project_root: Path
) -> None:
    """The producer-side validator also refuses cross-mode evidence, not only the consumer."""

    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, _, path, evidence = _bound_report(tmp_path, producer)
    unmarked = evidence.model_copy(update={"loopback_test_security_schema": None})
    with pytest.raises(ServedReportError, match="not loopback test evidence"):
        _validate(consumer, path, unmarked)
    assert _validate(consumer, path, evidence) == report


def _ca_bundle_with(tmp_path: Path, consumer: Any, *pems: bytes) -> None:
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    (tmp_path / binding.tls_ca_bundle_file).write_bytes(b"".join(pems))


def test_repeated_valid_ca_certificates_form_the_same_unique_set(
    tmp_path: Path, project_root: Path
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    report, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    bundle = tmp_path / binding.tls_ca_bundle_file
    pem = bundle.read_bytes()
    _ca_bundle_with(tmp_path, consumer, pem, pem)
    assert _validate(consumer, path, evidence) == report
    _ca_bundle_with(tmp_path, consumer, pem, pem, pem)
    assert _validate(consumer, path, evidence) == report


def test_a_repeated_ca_does_not_hide_an_added_certificate(
    tmp_path: Path, project_root: Path
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    pem = (tmp_path / binding.tls_ca_bundle_file).read_bytes()
    other = pem_certificate(new_authority("another trusted CA"))
    _ca_bundle_with(tmp_path, consumer, pem, other, pem)
    with pytest.raises(ServedReportError, match="differs from the profile"):
        _validate(consumer, path, evidence)


def test_a_repeated_ca_does_not_hide_an_omitted_trust_anchor(
    tmp_path: Path, project_root: Path
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    pem = (tmp_path / binding.tls_ca_bundle_file).read_bytes()
    # Two copies of an unrelated CA replace the recorded one entirely.
    other = pem_certificate(new_authority("unrelated CA"))
    assert other != pem
    _ca_bundle_with(tmp_path, consumer, other, other)
    with pytest.raises(ServedReportError, match="differs from the profile"):
        _validate(consumer, path, evidence)


@pytest.mark.parametrize("damage", ["unbalanced", "bad_base64", "empty"])
def test_malformed_certificate_blocks_are_refused(
    tmp_path: Path, project_root: Path, damage: str
) -> None:
    producer, consumer, _ = _contexts(tmp_path, project_root)
    _, _, path, evidence = _bound_report(tmp_path, producer)
    binding, _ = _route(consumer.settings.editor, FLUX_ROUTE)
    pem = (tmp_path / binding.tls_ca_bundle_file).read_bytes()
    if damage == "unbalanced":
        bundle = pem + b"-----BEGIN CERTIFICATE-----\n"
    elif damage == "bad_base64":
        bundle = pem + b"-----BEGIN CERTIFICATE-----\n!!!notbase64!!!\n-----END CERTIFICATE-----\n"
    else:
        bundle = b""
    _ca_bundle_with(tmp_path, consumer, bundle)
    with pytest.raises((ServedReportError, ssl.SSLError, ValueError)):
        _validate(consumer, path, evidence)


# Managed-only LocalEditorSettings fields an external listener must leave unset.
_MANAGED_ONLY_FIELDS = [
    "artifact_repository",
    "artifact_revision",
    "artifact_manifest_path",
    "model_snapshot_path",
    "transformer_artifact_repository",
    "transformer_artifact_revision",
    "transformer_artifact_manifest_path",
    "transformer_gguf_path",
    "text_encoder_artifact_repository",
    "text_encoder_artifact_revision",
    "text_encoder_artifact_manifest_path",
    "text_encoder_gguf_path",
    "weellm_revision",
    "model_package_id",
    "model_family",
    "model_variant",
    "model_task",
    "model_package_layout",
    "model_primary_format",
    "model_quantization_profile",
    "model_source_key_convention",
    "model_package_support_status",
    "resources",
    "gpu_lease",
    "dtype",
    "source_min_side",
    "source_max_side",
    "source_max_pixels",
    "source_size_multiple",
    "inference_steps",
    "enable_model_cpu_offload",
    "enable_vae_tiling",
    "enable_vae_slicing",
    "worker_memory_poll_seconds",
    "worker_shutdown_seconds",
    "worker_kill_seconds",
    "worker_startup_timeout_seconds",
    "worker_max_frame_bytes",
    "max_queue_depth",
    "max_batch_size",
    "batch_window_milliseconds",
    "weellm_prefetch",
    "weellm_cache_to_ram",
    "resource_probe_timeout_seconds",
    "guidance_scale",
    "strength",
    "qwen_image",
    "warm_pool",
    "flux_prompt_contract",
    "qwen_prompt_contract",
]


def _as_external_listener(managed: dict[str, Any]) -> dict[str, Any]:
    external = copy.deepcopy(managed)
    for name in _MANAGED_ONLY_FIELDS:
        external[name] = None
    external.update(
        flux_prompt_projections=[],
        reference_evaluation_enabled=False,
        reference_hard_limit=0,
        reference_soft_limit=0,
        # An external listener has no capacity-one managed-Qwen shape to satisfy.
        concurrency_mode="micro_batch",
        max_concurrent_requests=max(2, int(managed["max_concurrent_requests"] or 2)),
        deployment_mode="external",
        external_protocol="project_editor_v1",
        base_url="https://editor.example:443/v1",
        allow_remote_endpoint=True,
        service_api_key_file=".secrets/x.key",
        service=None,
        images_edit=None,
        backend=None,
        tls_ca_bundle_file=None,
    )
    return external


@pytest.mark.parametrize(
    "tamper",
    ["listener_budget", "external_listener", "external_flag_only"],
)
@pytest.mark.parametrize("route_id", [FLUX_ROUTE, CAPACITY_ONE_ROUTE])
def test_rehashed_listener_tampering_is_refused_through_composition(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    route_id: str,
    tamper: str,
) -> None:
    """The recorded listener is self-referential, so each of its own checks must fire."""

    from image_correction import correction_production as production

    producer, consumer, _ = _contexts(tmp_path, project_root, route_id=route_id)
    report, payload, path, _ = _bound_report(tmp_path, producer, route_id=route_id)
    listener = report["listener"]
    if tamper == "listener_budget":
        budgets = listener["resources"]["gpu_vram_budget_bytes"]
        budgets.update({gpu: int(value) + (1 << 30) for gpu, value in budgets.items()})
        expected = "listener budget differs from the evidence"
    elif tamper == "external_listener":
        external = _as_external_listener(listener)
        validated = validate_json_bounded(
            LocalEditorSettings,
            json.dumps(external),
            max_depth=MAX_STORED_JSON_DEPTH,
            context=EDIT_EVIDENCE_PROJECTION_CONTEXT,
        )
        assert validated.deployment_mode == "external"
        report["listener"] = external
        expected = "not a managed listener"
    else:
        listener["deployment_mode"] = "external"
        expected = "recorded listener settings are invalid"
    path, bound = _bind(path.parent, report, payload)
    path.write_text(bound.model_dump_json(), encoding="utf-8")
    resolved = _correction_consumer(tmp_path, consumer, path, route_id=route_id)
    monkeypatch.setattr(
        production, "_openai_images_token_counter", lambda *a, **kw: pytest.fail("composed")
    )
    with pytest.raises(
        production.CorrectionProductionError, match="evidence is unavailable or invalid"
    ) as refused:
        production.serve_correction_jobs(
            resolved, run_server=lambda *a, **kw: pytest.fail("server started")
        )
    assert re.search(expected, str(refused.value.__cause__))
