"""CPU overlay compositions with labelled security/artifact doubles; no live inference."""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_local_editor import capabilities as sdxl_capabilities
from test_resource_envelope import _inventory
from wp12_tls_material import new_authority, pem_certificate

import image_correction
from image_correction import b3_cluster_smoke as driver
from image_correction import (
    editor_service,
    embedding_server,
    images_edit_served_evidence,
    knowledge_server,
    managed_service_server,
    sam3_service,
    vlm_gateway,
)
from image_correction.config import ConfigurationError, load_service_settings
from image_correction.correction_production import (
    CorrectionProductionError,
    correction_production_from_settings,
)
from image_correction.openai_embeddings import (
    EmbeddingProbeEvidence,
    EmbeddingRoleObservation,
    EmbeddingRoleProbeEvidence,
)
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.service_boundary import InboundSecurity
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.support.embedding_service_profile import LEGACY_QWEN3_ENGINE
from tests.support.tracked_configs import copy_tracked_tree

ROUTE = "editor-images-edit"
PROFILE = "configs/services/correction.example.yaml"


@pytest.fixture
def overlay_inputs(tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    # ACL behavior is unchanged and outside this configuration-only regression.
    monkeypatch.setattr(driver, "restrict_file_permissions", lambda _path: None)
    (tmp_path / "configs/services").mkdir(parents=True)
    for name in (
        "vlm",
        "sam3",
        "editor-sdxl",
        "embedding",
        "knowledge",
        "correction",
        "vlm-b3",
        "sam3-b3",
        "editor-sdxl-b3",
        "embedding-b3",
    ):
        relative = f"configs/services/{name}.example.yaml"
        shutil.copyfile(project_root / relative, tmp_path / relative)
    for _version, prompt_relative, _blocks in VlmPromptRenderer._APPROVED_FILES.values():
        destination = tmp_path / prompt_relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project_root / prompt_relative, destination)
    # The root's language data (R-255): served-report hashes bind its table digests.
    copy_tracked_tree(project_root, tmp_path, "configs/languages")
    settings = driver.LauncherSettings.model_validate_json(
        (project_root / "scripts/b3-launcher.example.json").read_bytes()
    )
    return tmp_path, settings


def _set_fields(root: Path, fields: list[str]) -> None:
    path = root / PROFILE
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["editor"]["openai_images_routes"][ROUTE]["extension_fields"] = fields
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")


def test_import_origin() -> None:
    expected = Path(os.environ.get("B3_EXPECTED_SRC", str(Path(__file__).parents[2] / "src")))
    assert Path(image_correction.__file__).resolve().is_relative_to(expected.resolve())
    assert Path(driver.__file__).resolve().is_relative_to(expected.resolve())


@pytest.mark.parametrize("fields", [[], ["strength"], ["strength", "seed"], ["seed"]])
def test_qualifier_preserves_declared_fields(overlay_inputs: Any, fields: list[str]) -> None:
    root, settings = overlay_inputs
    _set_fields(root, fields)
    owned = driver.OwnedScratch.create(root)
    try:
        overlays = driver.build_overlays(settings, owned)
        qualifier = overlays["editor"].raw["editor"]["openai_images_routes"][ROUTE]
        correction = overlays["correction"].raw["editor"]["openai_images_routes"][ROUTE]
        assert qualifier["extension_fields"] == correction["extension_fields"] == fields
        assert overlays["editor"].raw["editor"]["local"]["images_edit"]["extension_fields"] == [
            "seed",
            "strength",
        ]
        # The source profile remains unchanged; the listener still supports its superset.
        assert (
            yaml.safe_load((root / PROFILE).read_text(encoding="utf-8"))["editor"][
                "openai_images_routes"
            ][ROUTE]["extension_fields"]
            == fields
        )
        qualifier["extension_fields"].append("test-only-mutation")
        assert correction["extension_fields"] == fields
    finally:
        owned.remove()


@given(st.lists(st.sampled_from(["seed", "strength"]), unique=True, max_size=2))
@hypothesis_settings(max_examples=5)
def test_generated_declared_subsets(
    tmp_path_factory: pytest.TempPathFactory, fields: list[str]
) -> None:
    # Function fixtures are intentionally absent: each generated example owns a fresh project.
    project = Path(__file__).resolve().parents[2]
    root = tmp_path_factory.mktemp("declared-subset")
    (root / "configs/services").mkdir(parents=True)
    for name in (
        "vlm",
        "sam3",
        "editor-sdxl",
        "embedding",
        "knowledge",
        "correction",
        "vlm-b3",
        "sam3-b3",
        "editor-sdxl-b3",
        "embedding-b3",
    ):
        relative = f"configs/services/{name}.example.yaml"
        shutil.copyfile(project / relative, root / relative)
    _set_fields(root, fields)
    settings = driver.LauncherSettings.model_validate_json(
        (project / "scripts/b3-launcher.example.json").read_bytes()
    )
    owned = driver.OwnedScratch.create(root)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(driver, "restrict_file_permissions", lambda _path: None)
            overlays = driver.build_overlays(settings, owned)
        assert overlays["editor"].resolved.settings.editor.openai_images_routes[
            ROUTE
        ].extension_fields == tuple(fields)
        assert overlays["correction"].resolved.settings.editor.openai_images_routes[
            ROUTE
        ].extension_fields == tuple(fields)
    finally:
        owned.remove()


def _bind_dummy_reports(
    overlays: dict[str, driver.Overlay], owned: driver.OwnedScratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind new synthetic reports to the *qualifier* binding; keep real validators."""
    import test_images_edit_served_evidence as reports

    monkeypatch.setattr(reports, "_served_capabilities", lambda _listener: sdxl_capabilities())
    producer = overlays["editor"].resolved
    binding, listener = reports._route(producer.settings.editor, ROUTE)
    identity = {
        "mode": "temporary_credentials_v1",
        "service_id": listener.service.service_id,
        "base_url": binding.base_url,
        "ca_certificates_sha256": ["a" * 64],
        "service_key_sha256": hashlib.sha256(b"test-owned-dummy-key").hexdigest(),
    }
    monkeypatch.setattr(
        images_edit_served_evidence, "loopback_served_security_identity", lambda *_args: identity
    )
    payload = reports._evidence_payload(binding, listener)
    capabilities = sdxl_capabilities().model_dump(mode="json")
    for name in ("capability_id", "backend_id", "model_revision"):
        payload[name] = capabilities[name]
    payload["prompt_projection"] = binding.prompt_projection
    payload["extension_fields_tested"] = list(binding.extension_fields)
    payload["loopback_test_security_schema"] = (
        images_edit_served_evidence.LOOPBACK_SERVED_SECURITY_SCHEMA
    )
    report = reports._report(
        producer.settings.editor, payload, route_id=ROUTE, project_root=owned.root
    )
    report.update(
        schema_version=images_edit_served_evidence.tls_report_schema_version(
            report["schema_version"]
        ),
        credential_loaded=True,
        cloud_called=False,
        loopback_test_security={
            "schema_version": images_edit_served_evidence.LOOPBACK_SERVED_SECURITY_SCHEMA,
            "producer": identity,
            "consumer": identity,
        },
    )
    directory = owned.root / "runs" / owned.run.name / "synthetic-report"
    directory.mkdir()
    path, evidence = reports._bind(directory, report, payload)
    path.write_text(evidence.model_dump_json(), encoding="utf-8")
    for name in ("editor", "correction"):
        overlay = overlays[name]
        overlay.raw["editor"]["openai_images_routes"][ROUTE].update(
            capability_evidence_path=path.relative_to(owned.root).as_posix(),
            capability_evidence_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        _reload(overlay, owned.root)
    knowledge = overlays["knowledge"]
    embedding = knowledge.raw["knowledge"]["embedding"]
    path = directory / "embedding.json"
    path.write_text(embedding_evidence(embedding).model_dump_json(), encoding="utf-8")
    embedding.update(
        capability_evidence_path=path.relative_to(owned.root).as_posix(),
        capability_evidence_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    _reload(knowledge, owned.root)


def embedding_evidence(
    embedding: dict[str, Any],
) -> EmbeddingProbeEvidence | EmbeddingRoleProbeEvidence:
    """The probe evidence the B3 driver binds for the block's policy (labelled dummy hashes)."""
    common: dict[str, Any] = {
        "protocol": "openai_embeddings",
        "protocol_revision": embedding["protocol_revision"],
        "endpoint_route": embedding["endpoint_route"],
        "base_url": embedding["endpoints"][0]["url"],
        "model": embedding["model"],
        "backend_revision": embedding["backend_revision"],
        "dimensions": embedding["dimensions"],
        "observed_batch_size": embedding["max_batch_inputs"],
    }
    if embedding["backend_extension_policy"] == "input_kind_header_v1":
        return EmbeddingRoleProbeEvidence(
            probe_revision="openai_embeddings_role_probe_v1",
            encoding_format=embedding["encoding_format"],
            backend_extension_policy="input_kind_header_v1",
            roles=tuple(
                EmbeddingRoleObservation(
                    input_kind=kind,
                    header_value=value,
                    acknowledged_value=value,
                    response_sha256=digit * 64,
                    vectors_sha256=digit * 64,
                )
                for kind, value, digit in (
                    ("query", "query-v1", "c"),
                    ("document", "document-v1", "d"),
                )
            ),
            **common,
        )
    assert embedding["backend_extension_policy"] == "forbid"
    return EmbeddingProbeEvidence(
        probe_revision="openai_embeddings_probe_v2",
        encoding_format=embedding["encoding_format"],
        response_sha256="b" * 64,
        **common,
    )


def _reload(overlay: driver.Overlay, root: Path) -> None:
    overlay.path.write_text(yaml.safe_dump(overlay.raw), encoding="utf-8")
    overlay.resolved = load_service_settings(overlay.path, root, driver.KINDS[overlay.service])


@pytest.fixture
def composed_inputs(
    overlay_inputs: Any, monkeypatch: pytest.MonkeyPatch, stub_served_runtime_metadata: Any
) -> Iterator[Any]:
    root, settings = overlay_inputs
    owned = driver.OwnedScratch.create(root)
    try:
        overlays = driver.build_overlays(settings, owned)
        # Public generated CA only; no credential files/directories are created or read.
        (owned.run / "ca.pem").write_bytes(pem_certificate(new_authority("CPU test-only CA")))
        security = InboundSecurity(tls_mode="service", api_key=LoadedSecret("dummy-key-" * 8))
        for module in (vlm_gateway, managed_service_server, embedding_server, knowledge_server):
            monkeypatch.setattr(module, "load_inbound_security", lambda *_a, **_kw: security)
        monkeypatch.setattr(SecretLoader, "load", lambda *_a: LoadedSecret("dummy-key-" * 8))
        monkeypatch.setattr(
            managed_service_server, "_load_editor_capabilities", lambda *_a: sdxl_capabilities()
        )
        # Missing model snapshots are explicit artifact doubles, not qualification evidence.
        monkeypatch.setattr(
            sam3_service, "verify_sam3_snapshot", lambda _r: owned.run / "dummy-sam3-snapshot"
        )
        dummy_snapshot = owned.root / "models" / owned.run.name
        owned.add_tree(dummy_snapshot)
        monkeypatch.setattr(
            editor_service,
            "verify_sdxl_inpaint_snapshot",
            lambda *_a, **_kw: dummy_snapshot,
        )
        # Actual resource admission against a labelled inventory; never discover host GPUs.
        monkeypatch.setattr(
            editor_service,
            "discover_resource_inventory",
            lambda *_a: _inventory(devices=((0, 64, 64), (1, 64, 64), (2, 64, 64), (3, 64, 64))),
        )
        _bind_dummy_reports(overlays, owned, monkeypatch)
        yield overlays, owned
    finally:
        owned.remove()


def test_all_six_overlay_loaders_and_real_compositions(composed_inputs: Any) -> None:
    overlays, owned = composed_inputs
    calls: list[tuple[str, int]] = []

    def runner(app: Any, **kwargs: Any) -> None:
        # Composition reached its listener boundary, but no listener/lifespan is started.
        calls.append((kwargs["host"], kwargs["port"]))

    pool: Any = SimpleNamespace(closed=False)

    def stop() -> None:
        pool.closed = True

    pool.stop = stop
    vlm_gateway.serve_vlm_gateway(
        overlays["vlm"].resolved, run_server=runner, pool_factory=lambda _resolved: pool
    )
    assert pool.closed
    managed_service_server.serve_sam3_service(overlays["sam3"].resolved, run_server=runner)
    managed_service_server.serve_editor_service(
        overlays["editor"].resolved,
        service_id=overlays["editor"].resolved.settings.editor.local.service.service_id,
        run_server=runner,
    )
    embedding = embedding_server.compose_managed_embedding_service(overlays["embedding"].resolved)
    try:
        assert embedding.app is not None
    finally:
        asyncio.run(embedding.service.close())
    knowledge = knowledge_server.compose_curator_service(overlays["knowledge"].resolved)
    assert knowledge.app is not None
    correction = correction_production_from_settings(overlays["correction"].resolved)
    try:
        assert correction.app is not None
        assert correction.route_capability_ids.keys() == {ROUTE}
        assert len(calls) == 3
        assert set(overlays) == set(driver.SERVICES)
        for name, overlay in overlays.items():
            assert overlay.resolved.settings.service_profile == name
            assert overlay.resolved.service_credential_root == owned.run
    finally:
        asyncio.run(correction.runtime.close())


def test_the_forbid_policy_still_composes_with_its_plain_probe_evidence(
    composed_inputs: Any,
) -> None:
    """The shipped example is ``input_kind_header_v1`` (above); ``forbid`` keeps working."""
    overlays, owned = composed_inputs
    knowledge = overlays["knowledge"]
    embedding = knowledge.raw["knowledge"]["embedding"]
    assert embedding["backend_extension_policy"] == "input_kind_header_v1"
    # Client-owned prompts exist for the qwen3_embedding family only (decision 560 made the
    # shipped example the server-owned VL family).
    embedding.update(
        backend_extension_policy="forbid",
        prompt_owner="client",
        family=LEGACY_QWEN3_ENGINE["family"],
        model=LEGACY_QWEN3_ENGINE["model"],
        instruction="Given an image-correction requirement, retrieve applicable authoritative "
        "reference evidence.",
    )
    path = owned.root / embedding["capability_evidence_path"]
    path.write_text(embedding_evidence(embedding).model_dump_json(), encoding="utf-8")
    embedding["capability_evidence_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    _reload(knowledge, owned.root)
    assert knowledge_server.compose_curator_service(knowledge.resolved).app is not None


def test_binding_mismatch_still_refuses_before_store(composed_inputs: Any) -> None:
    overlays, owned = composed_inputs
    correction = overlays["correction"]
    correction.raw["editor"]["openai_images_routes"][ROUTE]["extension_fields"] = ["strength"]
    _reload(correction, owned.root)
    with pytest.raises(CorrectionProductionError) as caught:
        correction_production_from_settings(correction.resolved)
    assert "recorded with other binding settings" in str(caught.value.__cause__)
    assert not (owned.root / correction.raw["correction"]["store"]["database_path"]).exists()


def test_cross_profile_copy_siblings(overlay_inputs: Any) -> None:
    root, settings = overlay_inputs
    source = load_service_settings(root / PROFILE, root, "correction").settings.editor
    owned = driver.OwnedScratch.create(root)
    try:
        overlays = driver.build_overlays(settings, owned)
        editor = overlays["editor"]
        binding = editor.resolved.settings.editor.openai_images_routes[ROUTE].model_dump()
        original = source.openai_images_routes[ROUTE].model_dump()
        # These four client fields intentionally change to the owned run's loopback wiring.
        rewired = {
            "base_url",
            "tls_ca_bundle_file",
            "service_api_key_file",
            "allow_remote_endpoint",
        }
        assert {k: v for k, v in binding.items() if k not in rewired} == {
            k: v for k, v in original.items() if k not in rewired
        }
        assert editor.resolved.settings.editor.services == source.services
        assert editor.raw["editor"]["local"] == editor.raw["editor"]["local_services"]["sdxl"]
        editor.raw["editor"]["services"][ROUTE]["enabled"] = False
        editor.raw["editor"]["local_services"]["sdxl"]["images_edit"]["extension_fields"].clear()
        assert overlays["correction"].raw["editor"]["services"][ROUTE]["enabled"]
        assert editor.raw["editor"]["local"]["images_edit"]["extension_fields"] == [
            "seed",
            "strength",
        ]
    finally:
        owned.remove()


def test_unsupported_declared_fields_refuse(overlay_inputs: Any) -> None:
    root, settings = overlay_inputs
    _set_fields(root, ["unqualified-field"])
    owned = driver.OwnedScratch.create(root)
    try:
        with pytest.raises(ConfigurationError):
            driver.build_overlays(settings, owned)
    finally:
        owned.remove()
