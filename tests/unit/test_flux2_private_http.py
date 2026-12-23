"""CPU contract checks; these never mint FLUX HTTP GPU evidence."""

from __future__ import annotations

import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import suppress
from copy import deepcopy
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from test_local_editor import capabilities, completed_result, make_request, png

from image_correction.config import (
    ConfigurationError,
    EditorServiceSelectionSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.flux2_editor import FLUX2_RUNTIME_REVISION
from image_correction.flux2_private_http import (
    FluxHttpError,
    FluxHttpReport,
    configuration_sha256,
    implementation_sha256,
    validate_flux_http_report,
)
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.vast_flow_profile import merge_overlay
from tests.config_factories import gguf_package_identity, safetensors_package_identity
from tests.support.module_view import ModuleView
from tests.support.qualification import TEST_FIXTURE_PLAN, TEST_QUALIFICATION
from tests.support.tracked_profiles import is_partial_overlay

REFERENCE_PROFILE = "configs/r1-private-flux-evaluation.example.yaml"
FLUX_IDENTITY = gguf_package_identity("flux2_klein_native_mask")
LAPTOP_REFERENCE_OVERLAY = "configs/overlays/flux-ref-laptop.yaml"
LAPTOP_REFERENCE_BASES = (
    "configs/dev.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)


def _laptop_document(project_root: Path, base: str) -> dict[str, Any]:
    raw = load_profile_yaml((project_root / base).read_text(encoding="utf-8"))
    fragment = load_profile_yaml(
        (project_root / LAPTOP_REFERENCE_OVERLAY).read_text(encoding="utf-8")
    )
    merge_overlay(raw, fragment)
    return raw


def _load_laptop_reference_profile(project_root: Path, base: str) -> ResolvedRuntimeSettings:
    raw = _laptop_document(project_root, base)
    return load_runtime_settings(base, project_root, encoded=yaml.safe_dump(raw).encode())


@pytest.mark.parametrize("base", LAPTOP_REFERENCE_BASES)
def test_laptop_reference_overlay_composes_only_native_mask_reference_controls(
    project_root: Path, base: str
) -> None:
    from image_correction.editor_worker_protocol import minimum_reference_request_frame_bytes

    assert is_partial_overlay(LAPTOP_REFERENCE_OVERLAY)
    assert not is_partial_overlay("configs/overlays/flux-ref-other.yaml")
    original = load_runtime_settings(base, project_root).settings.model_dump(mode="json")
    resolved = _load_laptop_reference_profile(project_root, base)
    merged = resolved.settings.model_dump(mode="json")
    local = resolved.settings.editor.local_services["flux2-klein"]
    assert local.max_batch_size is not None and local.worker_max_frame_bytes is not None
    minimum_frame = minimum_reference_request_frame_bytes(
        max_request_body_bytes=local.max_request_body_bytes,
        max_batch_size=local.max_batch_size,
    )
    assert minimum_frame == 179_485_360
    assert local.worker_max_frame_bytes >= minimum_frame

    # Assert the exact approved effective delta, including every inherited grant, model and
    # global-edit setting. A typo or an extra overlay field cannot hide in this comparison.
    assert original["editor"]["local_services"]["flux2-klein"]["reference_hard_limit"] == 0
    assert original["editor"]["local_services"]["flux2-klein"]["worker_max_frame_bytes"] == (
        134_217_728
    )
    assert (
        original["editor"]["openai_images_routes"]["flux2-klein-images-edit"][
            "max_reference_images"
        ]
        == 0
    )
    merge_overlay(
        original,
        {
            "editor": {
                "local_services": {
                    "flux2-klein": {
                        "worker_max_frame_bytes": 268_435_456,
                        "reference_evaluation_enabled": True,
                        "reference_hard_limit": 2,
                        "reference_soft_limit": 2,
                        "reference_overflow_mode": "strict",
                        "max_total_reference_pixels": 2_097_152,
                        "max_pixels_per_reference": 1_048_576,
                        "reference_size_policy": "one_size",
                        "prompt_projections": [
                            "flux_correction_compact_v1",
                            "flux_reference_compact_v2",
                        ],
                    }
                },
                "openai_images_routes": {
                    "flux2-klein-images-edit": {
                        "prompt_projection": "flux_reference_compact_v2",
                        "max_reference_images": 2,
                        "reference_max_pixels": 1_048_576,
                        "reference_size_policy": "one_size",
                        "max_raw_reference_pixels": 16_777_216,
                    }
                },
                "services": {"flux2-klein": {"reference_evaluation_enabled": True}},
            }
        },
    )
    assert merged == original
    assert local.flux_global_edit is not None and local.flux_global_edit.reference_hard_limit == 0
    assert (
        resolved.settings.editor.openai_images_routes[
            "flux2-klein-global-images-edit"
        ].max_reference_images
        == 0
    )


@pytest.mark.parametrize(
    ("section", "key", "invalid", "message"),
    [
        ("local", "worker_max_frame_bytes", 134_217_728, "reference input batch"),
        ("local", "reference_evaluation_enabled", False, "require reference_evaluation_enabled"),
        ("local", "reference_hard_limit", 5, "input ceiling"),
        ("local", "reference_soft_limit", 3, "soft limit exceeds hard limit"),
        ("local", "reference_overflow_mode", "drop", "reference_overflow_mode"),
        ("local", "max_total_reference_pixels", 1, "max_pixels_per_reference"),
        ("local", "max_pixels_per_reference", None, "requires max_pixels_per_reference"),
        ("local", "reference_size_policy", None, "requires reference_size_policy"),
        ("local", "prompt_projections", ["flux_correction_compact_v1"], "route prompt identity"),
        ("route", "prompt_projection", "flux_reference_compact_v1", "projection"),
        ("route", "max_reference_images", 3, "bounds exceed its managed editor"),
        ("route", "reference_max_pixels", None, "requires a reference_max_pixels cap"),
        ("route", "reference_size_policy", "per_reference", "size policy differs"),
        ("route", "max_raw_reference_pixels", None, "max_raw_reference_pixels is required"),
        ("service", "reference_evaluation_enabled", False, "reference setting differs"),
    ],
)
def test_laptop_reference_overlay_refuses_invalid_controls(
    project_root: Path, section: str, key: str, invalid: object, message: str
) -> None:
    base = LAPTOP_REFERENCE_BASES[0]
    raw = _laptop_document(project_root, base)
    editor = raw["editor"]
    controls = {
        "local": editor["local_services"]["flux2-klein"],
        "route": editor["openai_images_routes"]["flux2-klein-images-edit"],
        "service": editor["services"]["flux2-klein"],
    }
    controls[section][key] = invalid
    with pytest.raises(ConfigurationError) as error:
        load_runtime_settings(base, project_root, encoded=yaml.safe_dump(raw).encode())
    assert message in str(error.value.__cause__)


def _report_payload() -> dict[str, object]:
    first = "flux-http-a"
    second = "flux-http-b"
    return {
        "schema_version": "0.6",
        "evidence_type": "http_gpu_live",
        "test": "flux2_two_http_callers",
        "passed": True,
        "production_eligible": False,
        "evaluation_only": True,
        "pixel_exact_supported": False,
        "cloud_called": False,
        "credential_loaded": False,
        "route_id": "flux2-klein",
        "protocol": "project_editor_v1",
        "managed_service_id": "flux2-klein-editor",
        "server_pid": 1234,
        "base_url": "http://127.0.0.1:8101/v1",
        "package_id": "flux2-klein-4b-distilled-native-mask-gguf-v1",
        "capability_id": "flux2-native-mask-example",
        "backend_id": "flux2_klein_native_mask",
        "provider_id": "weellm_diffusers",
        "model_id": "flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        "model_revision": "e7b7dc27f91deacad38e78976d1f2b499d76a294",
        "runtime_revision": FLUX2_RUNTIME_REVISION,
        "package_identity": FLUX_IDENTITY.model_dump(mode="json"),
        "base_report_sha256": "1" * 64,
        "service_report_sha256": "2" * 64,
        "implementation_sha256": "3" * 64,
        "configuration_sha256": "4" * 64,
        "service_capacity_sha256": "c" * 64,
        "transport_config_sha256": "d" * 64,
        "prompt_sha256": "5" * 64,
        "gpu_ids": [0],
        "gpu_count": 1,
        "worker_count": 1,
        "max_concurrent_requests": 2,
        "max_batch_size": 2,
        "inputs": [
            {
                "request_id": first,
                "source_sha256": "6" * 64,
                "mask_sha256": "7" * 64,
                "width": 64,
                "height": 64,
                "seed": 3,
            },
            {
                "request_id": second,
                "source_sha256": "6" * 64,
                "mask_sha256": "8" * 64,
                "width": 64,
                "height": 64,
                "seed": 5,
            },
        ],
        "callers": [
            {
                "request_id": first,
                "submitted_monotonic": 1.0,
                "completed_monotonic": 3.0,
                "outcome": "completed",
            },
            {
                "request_id": second,
                "submitted_monotonic": 1.5,
                "completed_monotonic": 3.2,
                "outcome": "completed",
            },
        ],
        "observed_batch": {
            "slot": 0,
            "request_ids": [first, second],
            "started_monotonic": 1.6,
            "ended_monotonic": 3.0,
            "outcome": "completed",
            "admitted_monotonic": [1.0, 1.5],
        },
        "candidates": [
            {
                "request_id": request_id,
                "output_file": f"candidate-{request_id}.png",
                "provenance_file": f"provenance-{request_id}.json",
                "image_sha256": digest * 64,
                "provenance_sha256": digest * 64,
                "byte_count": 64,
                "width": 64,
                "height": 64,
                "raw_candidate_retained": True,
            }
            for request_id, digest in ((first, "a"), (second, "b"))
        ],
        "exercised_reference_count": 0,
        "reference_case": None,
        "reference_cap_refusal": None,
        # The r1-private budgets (6.0 GB VRAM above the 10 MiB baseline, 16.0 GB RAM).
        "memory_budget": {
            "check": "enforced",
            "vram_limit_mib": 6.0 * 1024 + 10,
            "ram_limit_bytes": 16 * 1024**3,
        },
        "scheduler_admitted": 2,
        "scheduler_completed": 2,
        "scheduler_rejected": 0,
        "scheduler_max_batch_size": 2,
        "wrong_capability_rejected": True,
        "wrong_capability_admission_unchanged": True,
        "model_resident_after": False,
        "lifecycle_cleanup_verified": True,
        "scheduler_worker_count_after": 0,
        "baseline_gpu": {
            "index": 0,
            "name": "test-gpu",
            "memory_total_mib": 1000,
            "memory_used_mib": 10,
            "driver_version": "test",
        },
        "peak_gpu_used_mib": 100,
        "after_gpu": {
            "index": 0,
            "name": "test-gpu",
            "memory_total_mib": 1000,
            "memory_used_mib": 10,
            "driver_version": "test",
        },
        "process_tree_peak_rss_bytes": 1,
        "process_reaped": True,
        "process_tree_reaped": True,
        "resource_returned": True,
        "teardown_complete": True,
    }


def test_report_requires_two_overlapping_callers_and_actual_batch() -> None:
    valid = _report_payload()
    FluxHttpReport.model_validate(valid)
    same_masks = deepcopy(valid)
    same_masks["inputs"][1]["mask_sha256"] = "7" * 64
    assert FluxHttpReport.model_validate(same_masks).inputs[1].mask_sha256 == "7" * 64
    mutations = []
    sequential = deepcopy(valid)
    sequential["callers"][0]["completed_monotonic"] = 1.4
    mutations.append(sequential)
    one_caller = deepcopy(valid)
    one_caller["callers"].pop()
    mutations.append(one_caller)
    split_batch = deepcopy(valid)
    split_batch["observed_batch"]["request_ids"] = ["flux-http-a"]
    mutations.append(split_batch)
    cpu = deepcopy(valid)
    cpu["evidence_type"] = "cpu_contract"
    mutations.append(cpu)
    no_raw = deepcopy(valid)
    no_raw["candidates"].pop()
    mutations.append(no_raw)
    duplicate_raw = deepcopy(valid)
    duplicate_raw["candidates"][1]["request_id"] = "flux-http-a"
    mutations.append(duplicate_raw)
    no_teardown = deepcopy(valid)
    no_teardown["process_tree_reaped"] = False
    mutations.append(no_teardown)
    high_vram = deepcopy(valid)
    high_vram["after_gpu"]["memory_used_mib"] = 100
    mutations.append(high_vram)
    production = deepcopy(valid)
    production["production_eligible"] = True
    mutations.append(production)
    duplicate_caller = deepcopy(valid)
    duplicate_caller["callers"][1]["request_id"] = "flux-http-a"
    mutations.append(duplicate_caller)
    failed_caller = deepcopy(valid)
    failed_caller["callers"][0]["outcome"] = "deadline_exceeded"
    mutations.append(failed_caller)
    wrong_artifact_name = deepcopy(valid)
    wrong_artifact_name["candidates"][0]["output_file"] = "candidate-flux-http-b.png"
    mutations.append(wrong_artifact_name)
    foreign_source = deepcopy(valid)
    foreign_source["inputs"][1]["source_sha256"] = "9" * 64
    mutations.append(foreign_source)
    changed_canvas = deepcopy(valid)
    changed_canvas["candidates"][0]["width"] = 32
    mutations.append(changed_canvas)
    changed_gpu = deepcopy(valid)
    changed_gpu["after_gpu"]["driver_version"] = "other-driver"
    mutations.append(changed_gpu)
    low_peak = deepcopy(valid)
    low_peak["peak_gpu_used_mib"] = 0
    mutations.append(low_peak)
    wrong_rejection = deepcopy(valid)
    wrong_rejection["wrong_capability_rejected"] = False
    mutations.append(wrong_rejection)
    # WP12-B2b QA P3-1: an enforced budget cannot record a peak above its own limits.
    above_vram = deepcopy(valid)
    above_vram["peak_gpu_used_mib"] = 6 * 1024 + 11
    mutations.append(above_vram)
    above_ram = deepcopy(valid)
    above_ram["process_tree_peak_rss_bytes"] = 16 * 1024**3 + 1
    mutations.append(above_ram)
    unmarked = deepcopy(valid)
    del unmarked["memory_budget"]
    mutations.append(unmarked)
    unknown_marker = deepcopy(valid)
    unknown_marker["memory_budget"]["check"] = "skipped"
    mutations.append(unknown_marker)
    old_schema = deepcopy(valid)
    old_schema["schema_version"] = "0.3"
    mutations.append(old_schema)
    for mutation in mutations:
        with pytest.raises(ValueError):
            FluxHttpReport.model_validate(mutation)
    # A bypassed diagnostic may record its real peak; only the validator refuses it.
    bypassed = deepcopy(above_vram)
    bypassed["memory_budget"]["check"] = "bypassed_diagnostic"
    assert FluxHttpReport.model_validate(bypassed).memory_budget.check == "bypassed_diagnostic"


def test_config_pair_topology_and_non_default_qualification_overrides(project_root: Path) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    route = resolved.settings.editor.services["flux2-klein"]
    assert route.reference_evaluation_enabled is True
    assert route.http_qualification is not None
    assert route.http_qualification.startup_timeout_seconds == 120.0
    original = route.model_dump(mode="python")
    original["http_evidence_path"] = None
    original["http_evidence_sha256"] = None
    EditorServiceSelectionSettings.model_validate(original)
    paired = EditorServiceSelectionSettings.model_validate(
        {
            **original,
            "http_evidence_path": "./runs/test/evidence.json",
            "http_evidence_sha256": "a" * 64,
        }
    )
    assert paired.http_evidence_sha256 == "a" * 64
    for changed in (
        {"http_evidence_path": "./runs/test/evidence.json"},
        {"http_evidence_sha256": "a" * 64},
        {
            "http_evidence_path": "./runs/test/evidence.json",
            "http_evidence_sha256": "invalid",
        },
        {"http_qualification": None},
    ):
        with pytest.raises(ValueError):
            EditorServiceSelectionSettings.model_validate({**original, **changed})
    override = route.model_copy(
        update={
            "http_qualification": route.http_qualification.model_copy(
                update={
                    "output_directory": "./runs/private-http-override",
                    "startup_timeout_seconds": 12.5,
                    "readiness_poll_milliseconds": 50,
                    "teardown_timeout_seconds": 9.5,
                }
            )
        }
    )
    changed = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={"services": {**resolved.settings.editor.services, "flux2-klein": override}}
            )
        }
    )
    changed_resolved = resolve_runtime_settings(changed, project_root)
    assert changed_resolved.component_paths["editor_route:flux2-klein:http_output"] == (
        project_root / "runs" / "private-http-override"
    )
    outside = route.model_copy(
        update={
            "http_evidence_path": "./.tmp/not-a-report.json",
            "http_evidence_sha256": "a" * 64,
        }
    )
    outside_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={"services": {**resolved.settings.editor.services, "flux2-klein": outside}}
            )
        }
    )
    with pytest.raises(ValueError):
        resolve_runtime_settings(outside_settings, project_root)
    alternate_root = resolved.settings.model_copy(
        update={
            "paths": resolved.settings.paths.model_copy(
                update={"output_root": "./runs/alternate-output-root"}
            )
        }
    )
    with pytest.raises(ValueError, match="HTTP qualification output must be under"):
        resolve_runtime_settings(alternate_root, project_root)
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                **resolved.settings.model_dump(mode="python"),
                "editor": {
                    **resolved.settings.editor.model_dump(mode="python"),
                    "services": {
                        **resolved.settings.editor.model_dump(mode="python")["services"],
                        "flux2-klein": {
                            **original,
                            "http_qualification": {
                                **route.http_qualification.model_dump(),
                                "startup_timeout_seconds": float("inf"),
                            },
                        },
                    },
                },
            }
        )


def test_config_digest_excludes_only_its_own_report_pair(project_root: Path) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    binding = SimpleNamespace(
        route_id="flux2-klein",
        base_report_sha256="1" * 64,
        service_report_sha256="2" * 64,
    )
    baseline = configuration_sha256(resolved, binding)
    route = resolved.settings.editor.services["flux2-klein"]
    bound = route.model_copy(
        update={
            "http_evidence_path": "./runs/test/evidence.json",
            "http_evidence_sha256": "a" * 64,
        }
    )
    changed = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={"services": {**resolved.settings.editor.services, "flux2-klein": bound}}
            )
        }
    )
    assert (
        configuration_sha256(resolve_runtime_settings(changed, project_root), binding) == baseline
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    altered = local.model_copy(update={"request_deadline_seconds": 42.0})
    changed = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={
                    "local_services": {
                        **resolved.settings.editor.local_services,
                        "flux2-klein": altered,
                    }
                }
            )
        }
    )
    assert (
        configuration_sha256(resolve_runtime_settings(changed, project_root), binding) != baseline
    )
    assert len(implementation_sha256()) == 64


def test_cpu_or_foreign_http_evidence_cannot_open_correction_gate(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    caps = SimpleNamespace(
        capability_id="flux2-native-mask-example",
        backend_id="flux2_klein_native_mask",
        provider_id="weellm_diffusers",
        model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
        runtime_revision=FLUX2_RUNTIME_REVISION,
    )
    binding = SimpleNamespace(
        route_id="flux2-klein",
        managed_service_id="flux2-klein-editor",
        base_url="http://127.0.0.1:8101/v1",
        capabilities=caps,
        base_report_sha256=local.service.capability_evidence_sha256,
        service_report_sha256=local.service.concurrency_evidence_sha256,
        source_sha256="6" * 64,
        source_width=64,
        source_height=64,
        batch_a_mask_sha256="7" * 64,
        batch_b_mask_sha256="8" * 64,
    )
    payload = _report_payload()
    payload["base_report_sha256"] = binding.base_report_sha256
    payload["service_report_sha256"] = binding.service_report_sha256
    payload["configuration_sha256"] = configuration_sha256(resolved, binding)
    payload["implementation_sha256"] = "e" * 64
    monkeypatch.setattr(module, "implementation_sha256", lambda: "e" * 64)
    monkeypatch.setattr(module, "_wire_config_digests", lambda *_args: ("c" * 64, "d" * 64))
    report_path = project_tmp / "cpu-fixture-only.json"
    monkeypatch.setattr(
        module,
        "_verified_evidence",
        lambda *_args, **_kwargs: (report_path, json.dumps(payload).encode()),
    )
    payload["evidence_type"] = "cpu_contract"
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    image = png(64, 64, color=(3, 4, 5))
    digest = hashlib.sha256(image).hexdigest()
    first_candidate = payload["candidates"][0]
    first_candidate["image_sha256"] = digest
    first_candidate["byte_count"] = len(image)
    (project_tmp / first_candidate["output_file"]).write_bytes(image)
    provenance = json.dumps(
        {
            "provenance_id": "flux-http-a-provenance",
            "request_id": "flux-http-a",
            "capability_id": binding.capabilities.capability_id,
            "raw_candidate_image_id": "flux-http-a-candidate",
            "raw_candidate_sha256": digest,
            "raw_candidate_byte_count": len(image),
            "raw_candidate_retained": True,
            "client_postprocessing": "none",
        }
    ).encode()
    first_candidate["provenance_sha256"] = hashlib.sha256(provenance).hexdigest()
    (project_tmp / first_candidate["provenance_file"]).write_bytes(provenance)
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    payload["evidence_type"] = "http_gpu_live"
    for field, foreign in (
        ("route_id", "foreign-private-route"),
        ("base_url", "http://127.0.0.1:8199/v1"),
        ("capability_id", "foreign-capability"),
        ("model_id", "foreign-model"),
        ("service_report_sha256", "f" * 64),
        ("implementation_sha256", "f" * 64),
        ("configuration_sha256", "f" * 64),
    ):
        original = payload[field]
        payload[field] = foreign
        with pytest.raises(FluxHttpError):
            validate_flux_http_report(resolved, binding)
        payload[field] = original
    # R2 P4a (D3): evidence of another package never qualifies the configured GGUF
    # package: another transformer digest, or a fully safetensors-labelled report.
    original_identity = payload["package_identity"]
    payload["package_identity"] = {**original_identity, "transformer_digest": "f" * 64}
    with pytest.raises(FluxHttpError) as raised:
        validate_flux_http_report(resolved, binding)
    assert "another package" in str(raised.value.__cause__)
    payload["package_identity"] = original_identity
    other = safetensors_package_identity("flux2_klein_native_mask")
    labelled = {
        "package_identity": other.model_dump(mode="json"),
        "package_id": other.package_id,
        "provider_id": other.provider_id,
        "model_id": other.model_id,
        "runtime_revision": other.runtime_revision,
    }
    originals = {key: payload[key] for key in labelled}
    payload.update(labelled)
    with pytest.raises(FluxHttpError) as raised:
        validate_flux_http_report(resolved, binding)
    assert "safetensors evidence cannot qualify a gguf package" in str(raised.value.__cause__)
    payload.update(originals)
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    (project_tmp / "candidate-flux-http-a.png").write_bytes(b"x" * 64)
    monkeypatch.setattr(module, "resolve_project_path", lambda _root, path, **_kwargs: Path(path))
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    (project_tmp / "candidate-flux-http-a.png").write_bytes(image)
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    provenance_path = project_tmp / first_candidate["provenance_file"]
    provenance_path.write_bytes(b"x" * (module.MAX_PROVENANCE_BYTES + 1))
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    provenance_path.write_bytes(provenance)
    import image_correction.safe_artifact_io as safe_io

    candidate_path = project_tmp / first_candidate["output_file"]
    real_open = os.open
    real_replace = os.replace
    swapped = False

    def swap_candidate_before_open(name: object, flags: int, *args: object) -> int:
        nonlocal swapped
        if Path(name) == candidate_path and not swapped:
            swapped = True
            real_replace(candidate_path, project_tmp / "candidate-backup.png")
            candidate_path.write_bytes(b"z" * len(image))
        return real_open(name, flags, *args)

    monkeypatch.setattr(safe_io.os, "open", swap_candidate_before_open)
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    assert swapped


def test_equal_approved_masks_still_require_each_frozen_caller_binding(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    binding = SimpleNamespace(
        route_id="flux2-klein",
        managed_service_id="flux2-klein-editor",
        base_url="http://127.0.0.1:8101/v1",
        capabilities=SimpleNamespace(
            capability_id="flux2-native-mask-example",
            backend_id="flux2_klein_native_mask",
            provider_id="weellm_diffusers",
            model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
            model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
            runtime_revision=FLUX2_RUNTIME_REVISION,
        ),
        base_report_sha256=local.service.capability_evidence_sha256,
        service_report_sha256=local.service.concurrency_evidence_sha256,
        source_sha256="6" * 64,
        source_width=64,
        source_height=64,
        batch_a_mask_sha256="7" * 64,
        batch_b_mask_sha256="7" * 64,
    )
    payload = _report_payload()
    payload["base_report_sha256"] = binding.base_report_sha256
    payload["service_report_sha256"] = binding.service_report_sha256
    payload["configuration_sha256"] = configuration_sha256(resolved, binding)
    payload["implementation_sha256"] = "e" * 64
    payload["inputs"][1]["mask_sha256"] = "7" * 64
    for candidate, color in zip(payload["candidates"], ((3, 4, 5), (6, 7, 8)), strict=True):
        image = png(64, 64, color=color)
        image_sha256 = hashlib.sha256(image).hexdigest()
        candidate["image_sha256"] = image_sha256
        candidate["byte_count"] = len(image)
        (project_tmp / candidate["output_file"]).write_bytes(image)
        provenance = json.dumps(
            {
                "provenance_id": f"{candidate['request_id']}-provenance",
                "request_id": candidate["request_id"],
                "capability_id": binding.capabilities.capability_id,
                "raw_candidate_image_id": f"{candidate['request_id']}-candidate",
                "raw_candidate_sha256": image_sha256,
                "raw_candidate_byte_count": len(image),
                "raw_candidate_retained": True,
                "client_postprocessing": "none",
            }
        ).encode()
        candidate["provenance_sha256"] = hashlib.sha256(provenance).hexdigest()
        (project_tmp / candidate["provenance_file"]).write_bytes(provenance)
    monkeypatch.setattr(module, "implementation_sha256", lambda: "e" * 64)
    monkeypatch.setattr(module, "_wire_config_digests", lambda *_args: ("c" * 64, "d" * 64))
    monkeypatch.setattr(
        module,
        "_verified_evidence",
        lambda *_args, **_kwargs: (project_tmp / "report.json", json.dumps(payload).encode()),
    )
    monkeypatch.setattr(module, "resolve_project_path", lambda _root, path, **_kw: Path(path))
    report = validate_flux_http_report(resolved, binding)
    assert report.inputs[0].mask_sha256 == report.inputs[1].mask_sha256

    first_candidate = payload["candidates"][0]
    provenance_path = project_tmp / first_candidate["provenance_file"]
    original_provenance = provenance_path.read_bytes()
    tampered_provenance = json.loads(original_provenance)
    tampered_provenance["reference_inputs"] = [
        {
            "order_index": 0,
            "reference_id": "ref-a",
            "image_id": "image-ref-a",
            "role": "illustration",
            "sha256": "a" * 64,
        }
    ]
    tampered_bytes = json.dumps(tampered_provenance).encode()
    provenance_path.write_bytes(tampered_bytes)
    first_candidate["provenance_sha256"] = hashlib.sha256(tampered_bytes).hexdigest()
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    provenance_path.write_bytes(original_provenance)
    first_candidate["provenance_sha256"] = hashlib.sha256(original_provenance).hexdigest()

    payload["inputs"][1]["mask_sha256"] = "8" * 64
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    payload["inputs"][1]["mask_sha256"] = "7" * 64
    payload["inputs"][1]["source_sha256"] = "9" * 64
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)
    payload["inputs"][1]["source_sha256"] = "6" * 64
    payload["callers"][0]["completed_monotonic"] = 1.4
    with pytest.raises(FluxHttpError):
        validate_flux_http_report(resolved, binding)


def test_http_caller_cancellation_reaps_owned_service_threads(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    released = Event()
    events: list[str] = []

    class Client:
        def __init__(self, _config: object) -> None:
            pass

        def __enter__(self) -> Client:
            return self

        def __exit__(self, *_args: object) -> None:
            events.append("client_closed")

        def edit(self, request: object) -> object:
            assert released.wait(timeout=5)
            events.append("caller_exited")
            return None

    monkeypatch.setattr(module, "EditorExternalClient", Client)
    monkeypatch.setattr(module, "_require_wrong_capability_rejection", lambda *_args: None)
    monkeypatch.setattr(module, "_service_info", lambda *_args: {"concurrency": {"admitted": 0}})
    monkeypatch.setattr(
        module,
        "_sample_owned",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt),
    )

    def stop(*_args: object) -> None:
        events.append("owned_process_stopped")
        released.set()

    monkeypatch.setattr(module, "_stop_owned", stop)
    caps = capabilities()
    requests = {
        request_id: make_request(request_id, active_capabilities=caps).model_copy(
            update={"seed": seed}
        )
        for request_id, seed in (("flux-http-a", 3), ("flux-http-b", 5))
    }
    binding = SimpleNamespace(base_url="http://127.0.0.1:8101/v1")
    process = SimpleNamespace(poll=lambda: None)
    with pytest.raises(KeyboardInterrupt):
        module._exercise_http_callers(
            binding,
            local,
            requests,
            project_tmp,
            process,
            None,
            [],
            [],
            misses=module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION),
            poll_seconds=0.05,
            fixture_plan=TEST_FIXTURE_PLAN,
        )
    assert events.count("caller_exited") == 2
    assert events.index("owned_process_stopped") < events.index("client_closed")


def test_injected_two_caller_transport_retains_raw_files_without_live_report(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None

    class Client:
        def __init__(self, _config: object) -> None:
            pass

        def __enter__(self) -> Client:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def edit(self, request: object) -> object:
            time.sleep(0.02)
            return completed_result(request)

    monkeypatch.setattr(module, "EditorExternalClient", Client)
    monkeypatch.setattr(module, "_require_wrong_capability_rejection", lambda *_args: None)
    info = {"concurrency": {"admitted": 0}}
    monkeypatch.setattr(module, "_service_info", lambda *_args: info)
    sample = module.GpuSample(
        index=0,
        name="test-gpu",
        memory_total_mib=8_000,
        memory_used_mib=10,
        driver_version="test",
    )
    monkeypatch.setattr(
        module,
        "_sample_owned",
        lambda _p, _j, _l, samples, rss, **_k: (samples.append(sample), rss.append(1024)),
    )
    caps = capabilities()
    requests = {
        request_id: make_request(request_id, active_capabilities=caps).model_copy(
            update={"seed": seed}
        )
        for request_id, seed in (("flux-http-a", 3), ("flux-http-b", 5))
    }
    binding = SimpleNamespace(base_url="http://127.0.0.1:8101/v1")
    process = SimpleNamespace(poll=lambda: None)
    result = module._exercise_http_callers(
        binding,
        local,
        requests,
        project_tmp,
        process,
        None,
        [],
        [],
        misses=module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION),
        poll_seconds=0.01,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    assert {item.request_id for item in result["callers"]} == {"flux-http-a", "flux-http-b"}
    assert len(result["candidates"]) == 2
    assert all((project_tmp / item.output_file).is_file() for item in result["candidates"])
    assert all((project_tmp / item.provenance_file).is_file() for item in result["candidates"])
    assert not (project_tmp / module.REPORT_NAME).exists()
    assert result["reference_case"] is None and result["reference_cap_refusal"] is None

    # Decision 59: a reference route probes the listener's refusal between the
    # wrong-capability check and the callers, and the probe must not touch admission.
    monkeypatch.setattr(module, "_service_info", lambda *_args: dict(info))
    probes: list[object] = []

    def probe(
        _base_url: str, request: object, _local: object, _timeout: float, *, fixture_plan: object
    ) -> str:
        # The caller must hand the profile's fixture plan on, never a source default.
        assert fixture_plan is TEST_FIXTURE_PLAN
        probes.append(request)
        return "refusal"

    monkeypatch.setattr(module, "_require_reference_cap_refusal", probe)
    monkeypatch.setattr(module, "_exercise_reference_request", lambda *_a, **_k: "case")
    capped = SimpleNamespace(request="capped-request")
    with_reference = project_tmp / "with-reference"
    with_reference.mkdir()
    result = module._exercise_http_callers(
        binding,
        local,
        requests,
        with_reference,
        process,
        None,
        [],
        [],
        misses=module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION),
        poll_seconds=0.01,
        reference_request=capped,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    assert probes == ["capped-request"]
    assert result["reference_cap_refusal"] == "refusal" and result["reference_case"] == "case"

    def admitting_probe(*_args: object, **_kwargs: object) -> str:
        info["concurrency"] = {"admitted": 1}
        return "refusal"

    monkeypatch.setattr(module, "_require_reference_cap_refusal", admitting_probe)
    changed = project_tmp / "probe-admitted"
    changed.mkdir()
    with pytest.raises(FluxHttpError, match="cap probe changed scheduler admission"):
        module._exercise_http_callers(
            binding,
            local,
            requests,
            changed,
            process,
            None,
            [],
            [],
            misses=module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION),
            poll_seconds=0.01,
            reference_request=capped,
            fixture_plan=TEST_FIXTURE_PLAN,
        )


@pytest.mark.parametrize(
    ("limit", "phase", "refusal"),
    [
        (0, "callers", "process-tree RAM sample is unavailable"),
        (100, "callers", "never answered while callers ran"),
        (100, "reference", "never answered while callers ran"),
    ],
)
def test_a_caller_phase_without_one_answered_sample_is_refused(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    phase: str,
    refusal: str,
) -> None:
    """A sample answered before the phase, with no model loaded, never stands for it."""

    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(REFERENCE_PROFILE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    board = {
        "index": 0,
        "name": "test-gpu",
        "memory_total_mib": 8_000,
        "memory_used_mib": 10,
        "driver_version": "test",
    }
    sampled = Event()

    class Client:
        def __init__(self, _config: object = None) -> None:
            pass

        def __enter__(self) -> Client:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def edit(self, request: object) -> object:
            assert sampled.wait(timeout=10)
            return completed_result(request) if phase == "callers" else None

    monkeypatch.setattr(module, "EditorExternalClient", Client)
    monkeypatch.setattr(module, "_require_wrong_capability_rejection", lambda *_args: None)
    monkeypatch.setattr(module, "_service_info", lambda *_args: {"concurrency": {"admitted": 0}})
    monkeypatch.setattr(module, "_stop_owned", lambda *_args: None)
    misses = module.OwnedSampleMisses.from_qualification(
        TEST_QUALIFICATION.model_copy(update={"max_consecutive_missed_samples": limit})
    )
    samples, rss_samples = [module.GpuSample.model_validate(board)], []
    process = SimpleNamespace(pid=123, poll=lambda: None)
    job = SimpleNamespace(process_ids=lambda: (123,))
    monkeypatch.setattr(module, "_gpu_memory_snapshot", lambda _ids: [dict(board)])
    monkeypatch.setattr(module, "_process_tree_rss_bytes", lambda _ids: 1024)
    module._sample_owned(process, job, local, samples, rss_samples, misses=misses)

    def silent_rss(_ids: object) -> None:
        sampled.set()

    monkeypatch.setattr(module, "_gpu_memory_snapshot", lambda _ids: [])
    monkeypatch.setattr(module, "_process_tree_rss_bytes", silent_rss)
    # The older whole-run rule is satisfied by the stale answer alone.
    misses.require_measured_run(samples, rss_samples)
    with pytest.raises(FluxHttpError, match=refusal) as caught:
        if phase == "callers":
            caps = capabilities()
            module._exercise_http_callers(
                SimpleNamespace(base_url="http://127.0.0.1:8101/v1"),
                local,
                {
                    request_id: make_request(request_id, active_capabilities=caps).model_copy(
                        update={"seed": seed}
                    )
                    for request_id, seed in (("flux-http-a", 3), ("flux-http-b", 5))
                },
                project_tmp,
                process,
                job,
                samples,
                rss_samples,
                misses=misses,
                poll_seconds=0.01,
                fixture_plan=TEST_FIXTURE_PLAN,
            )
        else:
            module._exercise_reference_request(
                Client(),
                SimpleNamespace(request="capped"),
                project_tmp,
                process,
                job,
                local,
                samples,
                rss_samples,
                misses=misses,
                poll_seconds=0.01,
            )
    assert caught.value.failed_check == "resource_sampling"
    assert len(samples) == 2 and rss_samples == [1024]


def test_owned_server_teardown_escalates_and_allows_fresh_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    events: list[str] = []

    class Job:
        def terminate(self) -> None:
            events.append("job_terminated")

    class Process:
        def __init__(self, pid: int, delay: bool) -> None:
            self.pid = pid
            self.delay = delay
            self.reaped = False

        def wait(self, timeout: float) -> int:
            assert 0 <= timeout <= 1.5
            if self.delay:
                self.delay = False
                raise subprocess.TimeoutExpired("test-owned-server", timeout)
            self.reaped = True
            events.append(f"reaped-{self.pid}")
            return 0

        def close(self) -> None:
            events.append(f"closed-{self.pid}")

    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "WindowsOwnedProcess", Process)

    first = Process(101, delay=True)
    module._stop_owned(first, Job(), 1.5)
    assert first.reaped
    assert events[:4] == ["job_terminated", "job_terminated", "reaped-101", "closed-101"]
    second = Process(102, delay=False)
    module._stop_owned(second, Job(), 1.5)
    assert second.reaped and events[-3:] == ["job_terminated", "reaped-102", "closed-102"]


def test_linux_teardown_requires_subreaper_proof_with_mock_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    stopped: list[float] = []
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))

    class Process:
        pid = 207

        def stop(self, *, timeout: float) -> None:
            stopped.append(timeout)

    monkeypatch.setattr(module, "LinuxOwnedProcess", Process)
    module._stop_owned(Process(), None, 2.5)
    assert stopped == [2.5]
    with pytest.raises(FluxHttpError, match="lacks subreaper ownership"):
        module._stop_owned(SimpleNamespace(pid=207), None, 2.5)


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux procfs")
def test_linux_tracker_counts_new_session_child_and_rejects_lingering_teardown(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module
    from image_correction.sam3_process_ownership import LinuxDescendantTracker

    child_code = (
        "import time; data=bytearray(8*1024*1024); "
        "data[::4096]=b'x'*(len(data[::4096])); time.sleep(30)"
    )
    server_code = (
        "import subprocess,sys,time; "
        f"p=subprocess.Popen([sys.executable,'-c',{child_code!r}],start_new_session=True); "
        "print(p.pid,flush=True); time.sleep(30)"
    )
    server = subprocess.Popen(
        [sys.executable, "-c", server_code],
        cwd=project_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    child_pid: int | None = None
    try:
        assert server.stdout is not None
        ready, _, _ = select.select([server.stdout], [], [], 5.0)
        assert ready
        child_pid = int(server.stdout.readline())
        tracker = LinuxDescendantTracker(server.pid)
        deadline = time.monotonic() + 5.0
        while child_pid not in tracker.process_ids() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert child_pid in tracker.process_ids()
        from image_correction.qwen_smoke import _process_rss_bytes

        server_rss = _process_rss_bytes(server.pid)
        aggregate = module._process_tree_rss_bytes(tracker.process_ids())
        assert server_rss is not None and aggregate is not None and aggregate > server_rss
        resolved = load_runtime_settings(
            "configs/r1-private-flux-evaluation.example.yaml", project_root
        )
        local = resolved.settings.editor.local_for_route("flux2-klein")
        assert local is not None
        gpu = module.GpuSample(
            index=0,
            name="test-gpu",
            memory_total_mib=8000,
            memory_used_mib=10,
            driver_version="test",
        )
        monkeypatch.setattr(module, "_gpu_sample", lambda _id: gpu)
        rss_samples: list[int] = []
        misses = module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION)
        module._sample_owned(server, tracker, local, [gpu], rss_samples, misses=misses)
        assert rss_samples[-1] >= aggregate
        assert local.resources is not None
        over_budget = local.resources.ram_budget_bytes + 1
        monkeypatch.setattr(
            module,
            "_process_tree_rss_bytes",
            lambda ids: over_budget if child_pid in ids else 0,
        )
        with pytest.raises(FluxHttpError, match="RAM budget"):
            module._sample_owned(server, tracker, local, [gpu], rss_samples, misses=misses)
        server.kill()
        server.wait(timeout=5.0)
        assert not module._owned_tree_gone(server.pid, tracker)
    finally:
        if child_pid is not None:
            with suppress(ProcessLookupError):
                os.kill(child_pid, signal.SIGKILL)
        if server.poll() is None:
            server.kill()
        server.wait(timeout=5.0)


def test_linux_http_setup_failure_refuses_before_gpu_with_mock_kernel(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, linux_guardian_setup_failure
) -> None:
    import image_correction.flux2_private_http as module
    from image_correction.sam3_process_ownership import ProcessOwnershipError

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "project_editor_python", lambda _root: Path(sys.executable))
    linux_guardian_setup_failure()
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    monkeypatch.setattr(
        module,
        "load_flux_route_binding",
        lambda *_a: SimpleNamespace(route_id="flux2-klein"),
    )
    monkeypatch.setattr(
        module,
        "_gpu_sample",
        lambda *_a: (_ for _ in ()).throw(AssertionError("GPU probe must not run")),
    )
    with pytest.raises(
        ProcessOwnershipError, match="PR_SET/GET_CHILD_SUBREAPER support and permission"
    ):
        module.run_flux_http_qualification(
            resolved,
            config_path=project_root / "configs/dev.yaml",
            route_id="flux2-klein",
            prompt="test",
            seed_a=3,
            seed_b=5,
        )


def test_linux_descendant_identity_tracking_fails_on_reuse_or_partial_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.sam3_process_ownership as ownership

    scans = iter(
        (
            {100: (1, "S", 10), 101: (100, "S", 20)},
            {100: (1, "S", 10), 101: (100, "S", 20)},
            {100: (1, "S", 10), 101: (100, "S", 20)},
            {100: (1, "Z", 10), 101: (1, "S", 20)},
            {100: (1, "Z", 10), 101: (1, "S", 21)},
        )
    )
    monkeypatch.setattr(ownership.sys, "platform", "linux")
    monkeypatch.setattr(
        ownership.LinuxDescendantTracker, "_scan", staticmethod(lambda: next(scans))
    )
    tracker = ownership.LinuxDescendantTracker(100)
    assert tracker.process_ids() == (100, 101)
    assert tracker.process_ids() == (101,)
    with pytest.raises(ownership.ProcessOwnershipError, match="PID identity changed"):
        tracker.process_ids()
    monkeypatch.setattr(
        ownership.LinuxDescendantTracker,
        "_scan",
        staticmethod(lambda: (_ for _ in ()).throw(ownership.ProcessOwnershipError("incomplete"))),
    )
    with pytest.raises(ownership.ProcessOwnershipError, match="incomplete"):
        tracker.process_ids()


def test_linux_procfs_identity_scan_is_bounded_and_rejects_malformed_entries(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.sam3_process_ownership as ownership

    with monkeypatch.context() as scoped:
        real_scandir = os.scandir
        scoped.setattr(ownership.os, "scandir", lambda _path: real_scandir(project_tmp))
        numeric = project_tmp / "100"
        numeric.mkdir()
        (project_tmp / "nonnumeric").mkdir()
        stat_file = numeric / "stat"

        def stat_record(*, start: int = 123, malformed: bool = False) -> bytes:
            if malformed:
                return b"not a procfs stat record"
            fields = [b"0"] * 20
            fields[0] = b"S"
            fields[1] = b"1"
            fields[2] = b"100"
            fields[3] = b"100"
            fields[19] = str(start).encode()
            return b"100 (test server with spaces) " + b" ".join(fields) + b"\n"

        stat_file.write_bytes(stat_record())
        assert ownership.LinuxDescendantTracker._scan()[100] == (1, "S", 123)
        stat_file.write_bytes(stat_record(malformed=True))
        with pytest.raises(ownership.ProcessOwnershipError, match="malformed"):
            ownership.LinuxDescendantTracker._scan()
        stat_file.write_bytes(b"x" * 4_097)
        with pytest.raises(ownership.ProcessOwnershipError, match="exceeded its bound"):
            ownership.LinuxDescendantTracker._scan()
        stat_file.unlink()
        assert ownership.LinuxDescendantTracker._scan() == {}
        scoped.setattr(
            ownership.os,
            "scandir",
            lambda _path: (_ for _ in ()).throw(PermissionError("test-owned restricted procfs")),
        )
        with pytest.raises(ownership.ProcessOwnershipError, match="unavailable"):
            ownership.LinuxDescendantTracker._scan()


def test_windows_cleanup_fails_closed_if_job_termination_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    events: list[str] = []

    class Job:
        def terminate(self) -> None:
            events.append("job_terminate_failed")
            raise RuntimeError("test-owned Job API failure")

    class Process:
        pid = 411

        def close(self) -> None:
            events.append("owned_process_closed")

    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "WindowsOwnedProcess", Process)

    with pytest.raises(FluxHttpError, match="Job cleanup failed"):
        module._stop_owned(Process(), Job(), 1.5)
    assert events == ["job_terminate_failed", "owned_process_closed"]


def test_http_wire_info_and_wrong_capability_parser_fail_closed(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    request = make_request("flux-http-wrong", active_capabilities=capabilities())
    replies = [
        httpx.Response(
            422,
            json={
                "error": {
                    "code": "capability_mismatch",
                    "message": "Rejected",
                    "retryable": False,
                }
            },
        ),
        httpx.Response(200, json={"accepted": True}),
        httpx.Response(422, text="not-json"),
        httpx.Response(
            422,
            json={
                "error": {
                    "code": "invalid_request",
                    "message": "Rejected",
                    "retryable": False,
                }
            },
        ),
        httpx.Response(422, content=b"x" * 4_097),
        httpx.Response(422, json={"error": ["invalid"]}),
        httpx.Response(
            422,
            json={
                "error": {
                    "code": "capability_mismatch",
                    "retryable": True,
                }
            },
        ),
    ]
    seen: list[str] = []

    real_client = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.method == "GET":
            return httpx.Response(200, stream=httpx.ByteStream(b'{"status":"configured"}'))
        return replies.pop(0)

    monkeypatch.setattr(
        module.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    assert module._service_info("http://127.0.0.1:8101/v1", 2.0) == {"status": "configured"}
    module._require_wrong_capability_rejection("http://127.0.0.1:8101/v1", request, 2.0)
    for _ in range(6):
        with pytest.raises(FluxHttpError):
            module._require_wrong_capability_rejection("http://127.0.0.1:8101/v1", request, 2.0)
    assert all(url.startswith("http://127.0.0.1:8101/v1/") for url in seen)
    caps = capabilities()
    binding = SimpleNamespace(capabilities=caps)
    valid = {
        "capabilities": caps.model_dump(mode="json"),
        "server_pid": 123,
        "recent_batches": [],
        "status": "configured",
    }
    module._require_service_info(valid, binding)
    for field, value in (
        ("server_pid", "123"),
        ("server_pid", True),
        ("recent_batches", None),
        ("status", "closed"),
    ):
        changed = {**valid, field: value}
        with pytest.raises(FluxHttpError):
            module._require_service_info(changed, binding)
    changed_capability = caps.model_copy(update={"capability_id": "foreign"})
    with pytest.raises(FluxHttpError):
        module._require_service_info(
            {**valid, "capabilities": changed_capability.model_dump(mode="json")}, binding
        )


def test_service_info_rejects_non_success_oversize_and_non_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    response_values = [
        (503, {"error": "unavailable"}),
        (200, "x" * (4 * 1024 * 1024 + 1)),
        (200, ["not-an-object"]),
    ]

    real_client = httpx.Client

    def handler(_request: httpx.Request) -> httpx.Response:
        status, body = response_values.pop(0)
        return httpx.Response(status, stream=httpx.ByteStream(json.dumps(body).encode()))

    monkeypatch.setattr(
        module.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    with pytest.raises(httpx.HTTPStatusError):
        module._service_info("http://127.0.0.1:8101/v1", 1.0)
    with pytest.raises(ValueError, match="protocol bound"):
        module._service_info("http://127.0.0.1:8101/v1", 1.0)
    with pytest.raises(ValueError, match="service-info is invalid"):
        module._service_info("http://127.0.0.1:8101/v1", 1.0)


def test_service_info_stream_stops_at_bound_and_propagates_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    yielded = 0

    class UnknownLengthStream(httpx.SyncByteStream):
        def __iter__(self):
            nonlocal yielded
            for _ in range(100):
                yielded += 1
                yield b"x" * 65_536

    real_client = httpx.Client

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=UnknownLengthStream())

    monkeypatch.setattr(
        module.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    with pytest.raises(ValueError, match="protocol bound"):
        module._service_info("http://127.0.0.1:8101/v1", 1.0)
    assert yielded <= 65

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("test-owned timeout", request=request)

    monkeypatch.setattr(
        module.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(timeout_handler), **kwargs),
    )
    with pytest.raises(httpx.ReadTimeout):
        module._service_info("http://127.0.0.1:8101/v1", 1.0)


def test_owned_ram_vram_sampling_and_report_publication_bounds(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    sample = module.GpuSample(
        index=0,
        name="test-gpu",
        memory_total_mib=8_000,
        memory_used_mib=10,
        driver_version="test",
    )
    process = SimpleNamespace(pid=123)
    job = SimpleNamespace(process_ids=lambda: (123,))
    monkeypatch.setattr(module, "_process_tree_rss_bytes", lambda _ids: 1024)
    monkeypatch.setattr(module, "_gpu_sample", lambda _gpu_id: sample)
    samples = [sample]
    rss: list[int] = []
    misses = module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION)
    module._sample_owned(process, job, local, samples, rss, misses=misses)
    assert rss == [1024] and len(samples) == 2
    monkeypatch.setattr(module, "_process_tree_rss_bytes", lambda _ids: None)
    with pytest.raises(FluxHttpError, match="RAM sample"):
        module._sample_owned(process, job, local, samples, rss, misses=misses)
    monkeypatch.setattr(module, "_process_tree_rss_bytes", lambda _ids: 32 * 1024**3)
    with pytest.raises(FluxHttpError, match="RAM budget"):
        module._sample_owned(process, job, local, samples, rss, misses=misses)
    monkeypatch.setattr(module, "_process_tree_rss_bytes", lambda _ids: 1024)
    high = sample.model_copy(update={"memory_used_mib": 7_000})
    monkeypatch.setattr(module, "_gpu_sample", lambda _gpu_id: high)
    with pytest.raises(FluxHttpError, match="VRAM budget"):
        module._sample_owned(process, job, local, samples, rss, misses=misses)
    # P3-1: the sampler and the report's marker share one limit computation.
    assert module._memory_limits(local, 10) == (6.0 * 1024 + 10, 16 * 1024**3)
    assert local.resources is not None
    smaller = local.resources.model_copy(
        update={"gpu_vram_budget_bytes": {0: 9 << 29}, "gpu_reserve_bytes": 1 << 29}
    )
    assert module._memory_limits(local.model_copy(update={"resources": smaller}), 0)[0] == (
        5.0 * 1024
    )
    with pytest.raises(FluxHttpError, match="memory budgets"):
        module._memory_limits(local.model_copy(update={"resources": None}), 10)
    path = project_tmp / "atomic-test.json"
    module._publish_report(path, {"passed": False, "test_only": True}, project_root=project_root)
    assert path.is_file() and not path.with_name(path.name + ".staging").exists()
    with pytest.raises(FluxHttpError, match="already exists"):
        module._publish_report(path, {"passed": False}, project_root=project_root)


def test_input_gpu_and_process_identity_probes_fail_closed(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module
    import image_correction.qwen_smoke as qwen_module

    data = b"test-owned-input"
    input_path = project_tmp / "input.bin"
    input_path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    assert module._read_input(input_path, digest, len(data), project_root=project_root) == data
    with pytest.raises(FluxHttpError):
        module._read_input(input_path, "0" * 64, len(data), project_root=project_root)
    with pytest.raises(FluxHttpError):
        module._read_input(input_path, digest, len(data) - 1, project_root=project_root)
    with pytest.raises(FluxHttpError):
        module._read_input(
            project_tmp / "missing.bin", digest, len(data), project_root=project_root
        )
    sample = {
        "index": 0,
        "name": "test-gpu",
        "memory_total_mib": 8_000,
        "memory_used_mib": 10,
        "driver_version": "test",
    }
    monkeypatch.setattr(module, "_gpu_memory_snapshot", lambda _ids: [sample])
    assert module._gpu_sample(0).index == 0
    monkeypatch.setattr(module, "_gpu_memory_snapshot", lambda _ids: [])
    with pytest.raises(FluxHttpError):
        module._gpu_sample(0)
    job = SimpleNamespace(process_ids=lambda: (123, 124))
    monkeypatch.setattr(qwen_module, "_process_rss_bytes", lambda _pid: None)
    assert module._owned_tree_gone(123, job)
    monkeypatch.setattr(qwen_module, "_process_rss_bytes", lambda _pid: 1024)
    assert not module._owned_tree_gone(123, job)
    monkeypatch.setattr(module, "linux_process_group_ids", lambda pid: (pid,))
    monkeypatch.setattr(qwen_module, "_process_rss_bytes", lambda _pid: None)
    assert module._owned_tree_gone(123, None)
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    binding = SimpleNamespace(
        route_id="flux2-klein",
        base_url=local.base_url,
        capabilities=capabilities(),
    )
    client = module._client_config(binding, local)
    # The wire client waits for a cold worker start plus inference.
    assert client.timeout_seconds == (
        local.request_deadline_seconds + local.worker_startup_timeout_seconds
    )
    capacity_digest, transport_digest = module._wire_config_digests(resolved, binding)
    assert len(capacity_digest) == len(transport_digest) == 64


def test_the_flux_capacity_digest_is_of_the_served_capacity_wire(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-QUAL-SIGNALS: the digest binds ``editor_capacity_wire``, which omits ``warm``."""

    from test_images_edit_signals_projection import served_service_configs

    import image_correction.flux2_private_http as module
    from image_correction.editor_service import editor_capacity_wire

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    binding = SimpleNamespace(
        route_id="flux2-klein", base_url=local.base_url, capabilities=capabilities()
    )
    plain, warm = served_service_configs()
    assert warm.warm is not None
    digests = []
    for config in (plain, warm):
        monkeypatch.setattr(
            module, "editor_service_config_from_settings", lambda *_a, _c=config, **_k: _c
        )
        digests.append(module._wire_config_digests(resolved, binding)[0])
    served = module._json_sha256(editor_capacity_wire(plain))
    assert digests == [served, served]


def test_the_flux_capacity_digest_equals_the_hash_of_what_the_real_app_serves(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-QUAL-SIGNALS: served ``capacity`` of the real editor app, with and without ``warm``."""

    import dataclasses

    from test_images_edit_signals_projection import (
        served_capacity_and_config,
        served_service_configs,
    )

    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    binding = SimpleNamespace(
        route_id="flux2-klein", base_url=local.base_url, capabilities=capabilities()
    )
    served, config = served_capacity_and_config()
    warm = served_service_configs()[1].warm
    assert warm is not None and "warm" not in served
    for variant in (config, dataclasses.replace(config, warm=warm)):
        monkeypatch.setattr(
            module, "editor_service_config_from_settings", lambda *_a, _c=variant, **_k: _c
        )
        assert module._wire_config_digests(resolved, binding)[0] == module._json_sha256(served)


def test_same_open_input_swap_and_oversize_fail_before_unbounded_read(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module
    import image_correction.safe_artifact_io as safe_io

    path = project_tmp / "input-swap.bin"
    original = b"original-owned-input"
    path.write_bytes(original)
    expected = hashlib.sha256(original).hexdigest()
    real_open = os.open
    real_replace = os.replace
    replaced = False

    def swap_before_open(name: object, flags: int, *args: object) -> int:
        nonlocal replaced
        if Path(name) == path and not replaced:
            replaced = True
            real_replace(path, project_tmp / "original-input-backup.bin")
            path.write_bytes(b"foreign-replacement")
        return real_open(name, flags, *args)

    monkeypatch.setattr(safe_io.os, "open", swap_before_open)
    with pytest.raises(FluxHttpError):
        module._read_input(path, expected, len(original), project_root=project_root)
    assert replaced
    monkeypatch.setattr(safe_io.os, "open", real_open)
    oversize = project_tmp / "oversize-input.bin"
    oversize.write_bytes(b"x" * 100)
    with pytest.raises(FluxHttpError):
        module._read_input(
            oversize,
            hashlib.sha256(b"x" * 100).hexdigest(),
            10,
            project_root=project_root,
        )


def test_report_publication_rejects_staging_substitution(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    target = project_tmp / "swapped-report.json"
    staging = target.with_name(target.name + ".staging")
    real_replace = os.replace
    swapped = False

    def replace_with_foreign(source: object, destination: object) -> None:
        nonlocal swapped
        if Path(source) == staging and Path(destination) == target:
            swapped = True
            real_replace(staging, project_tmp / "owned-stage-backup.json")
            staging.write_bytes(b'{"foreign":true}')
        real_replace(source, destination)

    monkeypatch.setattr(module.os, "replace", replace_with_foreign)
    with pytest.raises(FluxHttpError, match="identity changed"):
        module._publish_report(
            target, {"passed": False, "test_only": True}, project_root=project_root
        )
    assert swapped
    assert target.read_bytes() == b'{"foreign":true}'
    assert (project_tmp / "owned-stage-backup.json").is_file()
    monkeypatch.setattr(module.os, "replace", real_replace)
    second_target = project_tmp / "precheck-report.json"
    second_staging = second_target.with_name(second_target.name + ".staging")
    real_require = module._require_owned_artifact
    checks = 0

    def swap_before_precheck(path: Path, identity: object, *, project_root: Path) -> None:
        nonlocal checks
        checks += 1
        if path == second_staging and checks == 2:
            real_replace(second_staging, project_tmp / "precheck-owned-backup.json")
            second_staging.write_bytes(b'{"foreign":true}')
        real_require(path, identity, project_root=project_root)

    monkeypatch.setattr(module, "_require_owned_artifact", swap_before_precheck)
    with pytest.raises(FluxHttpError, match="identity changed"):
        module._publish_report(
            second_target,
            {"passed": False, "test_only": True},
            project_root=project_root,
        )
    assert checks >= 2 and not second_target.exists()
    monkeypatch.setattr(module, "_require_owned_artifact", real_require)
    third_target = project_tmp / "content-swap-report.json"
    third_staging = third_target.with_name(third_target.name + ".staging")

    def mutate_content_before_replace(source: object, destination: object) -> None:
        if Path(source) == third_staging and Path(destination) == third_target:
            original = third_staging.read_bytes()
            third_staging.write_bytes(b"x" * len(original))
        real_replace(source, destination)

    monkeypatch.setattr(module.os, "replace", mutate_content_before_replace)
    with pytest.raises(ValueError, match="identity does not match"):
        module._publish_report(
            third_target,
            {"passed": False, "test_only": True},
            project_root=project_root,
        )
    assert not third_target.exists()


@pytest.mark.parametrize(
    "failure_stage",
    (
        "startup_exit",
        "cli_startup_exit",
        "sampler_failure",
        "foreign_pid",
        "capacity",
        "dirty_start",
        "transport",
        "transport_then_silent_sampler",
        "capacity_changed",
        "foreign_pid_after",
        "scheduler",
        "rejected",
        "resident_after",
        "cleanup_after",
        "missing_batch",
        "missing_admission",
        "process_not_reaped",
        "tree_not_reaped",
        "report_validation",
        "spawn_failure",
        "spawn_rollback_failure",
        "linux_startup_exit",
    ),
)
def test_injected_http_runner_failure_reaps_child_without_live_report(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_stage: str,
) -> None:
    """Exercise owned runner control flow without a GPU, model or network request."""

    import image_correction.flux2_private_http as module

    if sys.platform == "linux":
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    if failure_stage.startswith("spawn_") and os.name != "nt":
        pytest.skip("Windows atomic Job launch is Windows-only")

    actual = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    source = png(64, 64, color=(15, 25, 35))
    mask_a = png(64, 64, color=0)
    mask_b = png(64, 64, color=255)
    for name, data in (
        ("source.png", source),
        ("mask-batch_a.png", mask_a),
        ("mask-batch_b.png", mask_b),
    ):
        (project_tmp / name).write_bytes(data)
    base = SimpleNamespace(
        source_file="source.png",
        source_sha256=hashlib.sha256(source).hexdigest(),
        source_width=64,
        source_height=64,
        cases=(
            SimpleNamespace(name="batch_a", mask_sha256=hashlib.sha256(mask_a).hexdigest()),
            SimpleNamespace(name="batch_b", mask_sha256=hashlib.sha256(mask_b).hexdigest()),
        ),
        resource_envelope=object(),
        package_identity=FLUX_IDENTITY,
    )
    output = project_tmp / "owned-http-output"
    component_paths = {
        "editor_route:flux2-klein:http_output": output,
        "editor_route:flux2-klein:capability_evidence": project_tmp / "base.json",
    }
    resolved = SimpleNamespace(
        settings=actual.settings,
        component_paths=component_paths,
        project_paths=SimpleNamespace(root=project_root, resolve=lambda *_args, **_kw: output),
    )
    binding = SimpleNamespace(
        route_id="flux2-klein",
        managed_service_id="flux2-klein-editor",
        base_url="http://127.0.0.1:8101/v1",
        capabilities=capabilities(),
        base_report_sha256="1" * 64,
        service_report_sha256="2" * 64,
    )
    monkeypatch.setattr(module, "load_flux_route_binding", lambda *_args: binding)

    def validate_named_route(projected, _base_path):
        assert projected.settings.editor.local is projected.settings.editor.local_for_route(
            "flux2-klein"
        )
        assert projected.settings.editor.local.backend == "flux2_klein_native_mask"
        return base

    monkeypatch.setattr(module, "validate_flux2_qualification_report", validate_named_route)
    monkeypatch.setattr(module, "_verified_package", lambda *_a, **_k: object())
    monkeypatch.setattr(
        module,
        "_recompute_reported_resource_envelope",
        lambda *_a: SimpleNamespace(
            effective_device_vram_bytes=6 * 1024**3,
            per_worker_host_ram_bytes=16 * 1024**3,
        ),
    )
    monkeypatch.setattr(module, "_backend_config", lambda *_a, **_k: object())
    monkeypatch.setattr(module, "_process_config", lambda *_a: object())
    monkeypatch.setattr(
        module, "resolve_project_path", lambda *_a, **_k: project_root / "configs/dev.yaml"
    )
    monkeypatch.setattr(
        module, "project_editor_python", lambda *_a: project_root / ".venv/Scripts/python.exe"
    )
    monkeypatch.setattr(module, "project_editor_environment", lambda *_a: {})
    monkeypatch.setattr(module, "_creation_flags", lambda: 0)
    monkeypatch.setattr(module, "_wire_config_digests", lambda *_a: ("c" * 64, "d" * 64))
    monkeypatch.setattr(module, "_json_sha256", lambda *_a: "c" * 64)
    monkeypatch.setattr(module, "_require_service_info", lambda *_a: None)
    sample = module.GpuSample(
        index=0,
        name="test-gpu",
        memory_total_mib=8_000,
        memory_used_mib=10,
        driver_version="test",
    )
    monkeypatch.setattr(module, "_gpu_sample", lambda *_a: sample)
    events: list[str] = []

    class Job:
        def __init__(self) -> None:
            events.append("job_created")

        def spawn_project_python(self, **kwargs: object) -> Process:
            assert kwargs["cleanup_timeout_seconds"] == (
                resolved.settings.editor.services[
                    "flux2-klein"
                ].http_qualification.teardown_timeout_seconds
            )
            events.append("spawn_attempt")
            if failure_stage.startswith("spawn_"):
                events.append("helper_rollback")
                raise RuntimeError("test-owned atomic spawn failure")
            return child

        def process_ids(self) -> tuple[int, ...]:
            return (123,)

        def close(self) -> None:
            events.append("job_closed")

    class Process:
        pid = 123

        def __init__(self) -> None:
            self.stopped = False

        def poll(self) -> int | None:
            if failure_stage in {"startup_exit", "cli_startup_exit", "linux_startup_exit"}:
                return 1
            return 0 if self.stopped else None

        def wait(self, timeout: float) -> int:
            events.append("direct_wait")
            if not self.stopped:
                raise subprocess.TimeoutExpired("test-owned child", timeout)
            return 0

    monkeypatch.setattr(module, "WindowsJob", Job)
    child = Process()
    spawn_arguments: dict[str, object] = {}
    if failure_stage == "linux_startup_exit":
        qualification = actual.settings.editor.services["flux2-klein"].http_qualification
        route = actual.settings.editor.services["flux2-klein"]
        actual.settings.editor.services["flux2-klein"] = route.model_copy(
            update={
                "http_qualification": type(qualification).model_validate(
                    {
                        **qualification.model_dump(),
                        "startup_timeout_seconds": 7.3,
                        "teardown_timeout_seconds": 0.82,
                    }
                )
            }
        )
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
        monkeypatch.setattr(module, "check_linux_ownership_setup", lambda *_a: None)
        monkeypatch.setattr(module, "LinuxOwnedProcess", Process)

        def linux_spawn(**kwargs):
            spawn_arguments.update(kwargs)
            events.append("spawn_attempt")
            return child

        monkeypatch.setattr(Process, "spawn", linux_spawn, raising=False)
        child.cleanup_verified = True
    monkeypatch.setattr(
        module.subprocess,
        "Popen",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unsafe Popen")),
    )
    monkeypatch.setattr(
        module,
        "_sample_owned",
        lambda _p, _j, _l, samples, rss, **_k: (
            (_ for _ in ()).throw(RuntimeError("sample unavailable"))
            if failure_stage == "sampler_failure"
            else (samples.append(sample), rss.append(1024))
        ),
    )
    monkeypatch.setattr(module, "_owned_ids", lambda *_a: (123,))
    before = {
        "server_pid": 123,
        "capacity": {},
        "concurrency": {"admitted": 0},
        "recent_batches": [],
    }
    after = {
        "server_pid": 123,
        "capacity": {},
        "model_resident": False,
        "concurrency": {
            "admitted": 2,
            "completed": 2,
            "rejected": 0,
            "max_batch_size": 2,
            "worker_count": 0,
        },
        "lifecycle": {"cleanup_verified": True},
        "recent_batches": [_report_payload()["observed_batch"]],
    }
    if failure_stage == "foreign_pid":
        before["server_pid"] = 999
    if failure_stage == "capacity":
        monkeypatch.setattr(module, "_json_sha256", lambda *_a: "foreign-capacity")
    if failure_stage == "dirty_start":
        before["concurrency"]["admitted"] = 1
    if failure_stage == "scheduler":
        after["concurrency"]["completed"] = 1
    if failure_stage == "rejected":
        after["concurrency"]["rejected"] = 1
    if failure_stage == "missing_batch":
        after["recent_batches"] = []
    if failure_stage == "missing_admission":
        # R2 P2-A: a batch recorded without per-caller admission times is refused.
        legacy_batch = dict(_report_payload()["observed_batch"])
        del legacy_batch["admitted_monotonic"]
        after["recent_batches"] = [legacy_batch]
    if failure_stage == "foreign_pid_after":
        after["server_pid"] = 999
    if failure_stage == "resident_after":
        after["model_resident"] = True
    if failure_stage == "cleanup_after":
        after["lifecycle"]["cleanup_verified"] = False
    if failure_stage == "capacity_changed":
        digests = iter(("c" * 64, "foreign-capacity"))
        monkeypatch.setattr(module, "_json_sha256", lambda *_a: next(digests))
    info_calls = iter((before, after))
    monkeypatch.setattr(module, "_service_info", lambda *_a: next(info_calls))
    monkeypatch.setattr(
        module,
        "_settled_service_info",
        lambda base_url, _expected, **_kwargs: module._service_info(base_url, 1.0),
    )
    call_attempts: list[bool] = []
    if failure_stage.startswith("transport"):

        def silent_sampler(*_args: object) -> None:
            raise FluxHttpError(
                "synthetic silent sampler",
                failed_check=module.QualificationCheck.RESOURCE_SAMPLING,
            )

        def fail_calls(*_args: object, **_kwargs: object) -> None:
            call_attempts.append(True)
            if failure_stage == "transport_then_silent_sampler":
                monkeypatch.setattr(module, "_gpu_sample", silent_sampler)
            raise RuntimeError("synthetic transport failure")

        monkeypatch.setattr(module, "_exercise_http_callers", fail_calls)
    else:
        synthetic = _report_payload()

        def complete_calls(*_args: object, **_kwargs: object) -> dict[str, object]:
            call_attempts.append(True)
            return {
                "inputs": synthetic["inputs"],
                "callers": synthetic["callers"],
                "candidates": synthetic["candidates"],
                "reference_case": None,
                "reference_cap_refusal": None,
            }

        monkeypatch.setattr(
            module,
            "_exercise_http_callers",
            complete_calls,
        )
        monkeypatch.setattr(module, "configuration_sha256", lambda *_a: "4" * 64)
        if failure_stage == "report_validation":
            monkeypatch.setattr(
                module.FluxHttpReport,
                "model_validate",
                classmethod(
                    lambda _cls, _payload: (_ for _ in ()).throw(ValueError("CPU fixture"))
                ),
            )

    def stop_child(*_args: object) -> None:
        child.stopped = failure_stage != "process_not_reaped"
        events.append("stopped")

    if not failure_stage.startswith("spawn_"):
        monkeypatch.setattr(module, "_stop_owned", stop_child)
    monkeypatch.setattr(module, "_owned_tree_gone", lambda *_a: failure_stage != "tree_not_reaped")
    expected = (
        "publication failed" if failure_stage == "report_validation" else "qualification failed"
    )
    if failure_stage == "cli_startup_exit":
        import image_correction.cli as cli_module

        monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_a: resolved)
        monkeypatch.setattr(cli_module, "_require_project_environment", lambda *_a: None)
        assert (
            cli_module.main(
                [
                    "flux2-http-qualification",
                    "--project-root",
                    str(project_root),
                    "--config",
                    "configs/flux2-klein-native-mask.example.yaml",
                    "--route-id",
                    "flux2-klein",
                    "--prompt",
                    "Improve local texture",
                    "--seed-a",
                    "3",
                    "--seed-b",
                    "5",
                    "--confirm-live",
                ]
            )
            == 2
        )
    else:
        with pytest.raises(FluxHttpError, match=expected):
            module.run_flux_http_qualification(
                resolved,
                config_path=project_root / "configs/dev.yaml",
                route_id="flux2-klein",
                prompt="Improve local texture",
                seed_a=3,
                seed_b=5,
            )
    if failure_stage == "linux_startup_exit":
        assert events == ["spawn_attempt", "stopped"]
        assert spawn_arguments["startup_timeout_seconds"] == 7.3
        assert spawn_arguments["shutdown_seconds"] == pytest.approx(0.41)
        assert spawn_arguments["kill_seconds"] == pytest.approx(0.41)
        # The served editor's lease-holding compute guardians deposit with this root.
        assert spawn_arguments["lease_custody"] is True
        assert "inherit_fds" not in spawn_arguments
    elif failure_stage.startswith("spawn_"):
        assert events == ["job_created", "spawn_attempt", "helper_rollback", "job_closed"]
    else:
        assert events == ["job_created", "spawn_attempt", "stopped", "job_closed"]
    if failure_stage == "foreign_pid":
        assert not call_attempts
    assert (output / "http-failure.json").is_file()
    failure_record = json.loads((output / "http-failure.json").read_text(encoding="utf-8"))
    named_conditions = {
        "scheduler": "completed",
        "rejected": "rejected",
        "resident_after": "model_resident",
        "cleanup_after": "cleanup_verified",
    }
    if failure_stage in named_conditions:
        assert failure_record["failed_check"] == named_conditions[failure_stage]
        # WP5 (b): the failure names the idle sub-condition that did not hold.
        assert failure_record["error_reason"] == (
            "FLUX HTTP scheduler or idle cleanup differs: " + named_conditions[failure_stage]
        )
    if failure_stage == "missing_admission":
        assert failure_record["failed_check"] == "batch_admission"
        assert failure_record["error_reason"] == "FLUX HTTP batch lacks caller admission times"
    if failure_stage.startswith("transport"):
        # A sampler that is silent after the run never replaces the run's own failure.
        assert failure_record["error_type"] == "RuntimeError"
        assert failure_record["failed_check"] != "resource_sampling"
    if failure_stage == "sampler_failure":
        assert failure_record["error_reason"] is None
    assert not (output / module.REPORT_NAME).exists()


def test_runner_preflight_rejects_unbounded_prompt_and_seed_without_gpu(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    if sys.platform == "linux":
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    monkeypatch.setattr(
        module,
        "load_flux_route_binding",
        lambda *_args: SimpleNamespace(route_id="flux2-klein"),
    )
    for prompt, seed in (("", 3), ("valid prompt", -1), ("valid prompt", True)):
        with pytest.raises(FluxHttpError):
            module.run_flux_http_qualification(
                resolved,
                config_path=project_root / "configs/dev.yaml",
                route_id="flux2-klein",
                prompt=prompt,
                seed_a=seed,
                seed_b=5,
            )
    route = resolved.settings.editor.services["flux2-klein"]
    missing_qualification = route.model_copy(update={"http_qualification": None})
    missing_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={
                    "services": {
                        **resolved.settings.editor.services,
                        "flux2-klein": missing_qualification,
                    }
                }
            )
        }
    )
    with pytest.raises(FluxHttpError, match="settings are absent"):
        module.run_flux_http_qualification(
            SimpleNamespace(settings=missing_settings),
            config_path=project_root / "configs/dev.yaml",
            route_id="flux2-klein",
            prompt="valid",
            seed_a=3,
            seed_b=5,
        )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    missing_artifact = local.model_copy(update={"model_snapshot_path": None})
    incomplete_settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={
                    "local_services": {
                        **resolved.settings.editor.local_services,
                        "flux2-klein": missing_artifact,
                    }
                }
            )
        }
    )
    with pytest.raises(FluxHttpError, match="artifact or GPU topology"):
        module.run_flux_http_qualification(
            SimpleNamespace(settings=incomplete_settings),
            config_path=project_root / "configs/dev.yaml",
            route_id="flux2-klein",
            prompt="valid",
            seed_a=3,
            seed_b=5,
        )
    changed_paths = {
        **resolved.component_paths,
        "editor_route:flux2-klein:http_output": project_root / ".tmp/foreign-output",
    }
    with pytest.raises(FluxHttpError, match="output path changed"):
        module.run_flux_http_qualification(
            SimpleNamespace(
                settings=resolved.settings,
                component_paths=changed_paths,
                project_paths=resolved.project_paths,
            ),
            config_path=project_root / "configs/dev.yaml",
            route_id="flux2-klein",
            prompt="valid",
            seed_a=3,
            seed_b=5,
        )


@pytest.mark.parametrize(
    "service_update",
    [
        {"tls_mode": "service"},
        {"tls_mode": "proxy"},
        {"inbound_api_key_file": "./.secrets/flux-inbound.api-key"},
    ],
)
def test_runner_preflight_refuses_a_tls_or_keyed_listener_without_gpu(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, service_update: dict[str, str]
) -> None:
    """QA round 2 item 8: the plain loopback harness refuses before any process starts."""

    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    monkeypatch.setattr(
        module,
        "load_flux_route_binding",
        lambda *_args: SimpleNamespace(route_id="flux2-klein"),
    )
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    assert local.service.tls.mode == "none" and local.service.inbound_api_key_file is None
    updates: dict[str, object] = {}
    if "tls_mode" in service_update:
        updates["tls"] = local.service.tls.model_copy(update={"mode": service_update["tls_mode"]})
    if "inbound_api_key_file" in service_update:
        updates["inbound_api_key_file"] = service_update["inbound_api_key_file"]
    # model_copy skips validation: only the harness preflight is under test here.
    changed = local.model_copy(update={"service": local.service.model_copy(update=updates)})
    settings = resolved.settings.model_copy(
        update={
            "editor": resolved.settings.editor.model_copy(
                update={
                    "local_services": {
                        **resolved.settings.editor.local_services,
                        "flux2-klein": changed,
                    }
                }
            )
        }
    )
    with pytest.raises(FluxHttpError, match="plaintext listener without an inbound key"):
        module.run_flux_http_qualification(
            SimpleNamespace(settings=settings),
            config_path=project_root / "configs/dev.yaml",
            route_id="flux2-klein",
            prompt="valid",
            seed_a=3,
            seed_b=5,
        )


def test_qualification_child_entrypoint_preserves_linux_parent_death_and_windows_launcher(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.config as config_module
    import image_correction.flux2_private_http as module
    import image_correction.managed_service_server as server_module

    events: list[str] = []
    monkeypatch.setattr(config_module, "load_runtime_settings", lambda *_a: object())
    monkeypatch.setattr(
        server_module,
        "serve_editor_service",
        lambda _resolved, *, service_id, http_qualification_child: events.append(
            service_id if http_qualification_child is True else "not-child"
        ),
    )
    if module.sys.platform == "linux":
        monkeypatch.setattr(module, "establish_linux_parent_death", lambda _pid: None)
    args = [
        "flux2_private_http",
        "--serve-child",
        "--parent-pid",
        str(os.getppid()),
        "--project-root",
        str(project_root),
        "--config",
        "configs/dev.yaml",
        "--service-id",
        "flux2-klein-editor",
    ]
    monkeypatch.setattr(module.sys, "argv", args)
    # As launched: the parent names its package root (``process_origin``).
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    assert module.main() == 0
    assert events == ["flux2-klein-editor"]
    args[3] = str(os.getppid() + 10_000)
    monkeypatch.setattr(module.sys, "argv", args)
    if module.sys.platform == "linux":

        def reject_parent(_pid: int) -> None:
            raise RuntimeError("test parent identity mismatch")

        monkeypatch.setattr(module, "establish_linux_parent_death", reject_parent)
        with pytest.raises(RuntimeError, match="parent identity mismatch"):
            module.main()
    else:
        assert module.main() == 0
        args[3] = "0"
        monkeypatch.setattr(module.sys, "argv", args)
        assert module.main() == 2
    assert events == (
        ["flux2-klein-editor"]
        if module.sys.platform == "linux"
        else [
            "flux2-klein-editor",
            "flux2-klein-editor",
        ]
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows venv launcher and Job only")
def test_windows_venv_launcher_and_real_child_share_the_owned_job(
    project_root: Path, project_tmp: Path
) -> None:
    if not (project_root / ".venv").exists():
        pytest.skip(
            "needs the project-root .venv interpreter; a git worktree reuses the canonical "
            ".venv read-only and has none of its own (AGENTS.md section 4)"
        )
    from image_correction.editor_process import _creation_flags, project_editor_python
    from image_correction.sam3_process_ownership import WindowsJob

    environment = {}
    for name in ("SystemRoot", "WINDIR", "COMSPEC"):
        matching = next((key for key in os.environ if key.casefold() == name.casefold()), None)
        if matching is not None:
            environment[matching] = os.environ[matching]
    environment.update(
        TEMP=str(project_tmp),
        TMP=str(project_tmp),
        PYTHONPYCACHEPREFIX=str(project_tmp / "pycache"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    job = WindowsJob()
    process = job.spawn_project_python(
        project_root=project_root,
        argv=[
            str(project_editor_python(project_root)),
            "-c",
            "import os,time; print(os.getpid(), os.getppid(), flush=True); time.sleep(10)",
        ],
        cwd=project_root,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=_creation_flags(),
        cleanup_timeout_seconds=12.0,
    )
    try:
        assert process.stdout is not None
        output: list[bytes] = []
        reader = Thread(target=lambda: output.append(process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout=5)
        assert not reader.is_alive() and len(output) == 1
        real_pid, wrapper_parent_pid = (int(value) for value in output[0].split())
        ids = job.process_ids()
        assert wrapper_parent_pid == process.pid != os.getpid()
        assert {process.pid, real_pid}.issubset(ids)
    finally:
        try:
            job.terminate()
        finally:
            try:
                process.close()
            finally:
                job.close()
    assert process.poll() is not None


def _asymmetric_png(width: int = 64, height: int = 64) -> bytes:
    """Synthetic source whose mirror, flip and rotation derivations all differ."""

    import io

    from PIL import Image

    image = Image.new("RGB", (width, height))
    image.putdata(
        [(x * 4 % 256, y * 3 % 256, (x * y) % 256) for y in range(height) for x in range(width)]
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _reference_capabilities(limit: int = 3) -> object:
    from image_correction.editor_contracts import EditorCapabilities, ReferenceSupport

    return EditorCapabilities.model_validate(
        {
            **capabilities(capability_id="flux2-references-example").model_dump(mode="python"),
            "reference_support": ReferenceSupport.MULTIPLE,
            "max_reference_images": limit,
        }
    )


def test_reference_request_carries_exact_ordered_hard_limit() -> None:
    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize

    source = _asymmetric_png()
    mask = png(64, 64, color=255)
    binding = SimpleNamespace(capabilities=_reference_capabilities())
    request = module._reference_request(
        source,
        mask,
        ImageSize(width=64, height=64),
        binding,
        prompt="Improve local texture",
        seed=7,
        count=3,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    assert request.schema_version == "0.2"
    assert request.request_id == module.REFERENCE_REQUEST_ID
    # Decision 54: the transport prompt is the compact projection of the request's own
    # bindings, naming every ordered reference image after the SOURCE.
    from image_correction.flux_reference_prompt import compile_flux_reference_instruction

    assert request.transport_prompt == compile_flux_reference_instruction(request)
    # R3-A1: each reference is named by its test-owned subject and its position.
    assert (
        "Use the mirror source derivation from image 2, the flip source derivation"
        " from image 3 and the rotate source derivation from image 4."
    ) in request.transport_prompt
    for ordinal, label in ((2, "mirror"), (3, "flip"), (4, "rotate")):
        assert f"Image {ordinal} shows the {label} source derivation." in (request.transport_prompt)
    assert "reference-0" not in request.transport_prompt
    assert [item.reference_id for item in request.references] == [
        "reference-0",
        "reference-1",
        "reference-2",
    ]
    assert len({item.image.descriptor.sha256 for item in request.references}) == 3
    assert request.edits[0].reference_ids == ("reference-0", "reference-1", "reference-2")
    assert request.seed == 7
    two = module._reference_request(
        source,
        mask,
        ImageSize(width=64, height=64),
        binding,
        prompt="Improve local texture",
        seed=7,
        count=2,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    assert [item.image.descriptor.sha256 for item in two.references] == [
        item.image.descriptor.sha256 for item in request.references[:2]
    ]
    assert (
        "Use the mirror source derivation from image 2 and the flip source derivation"
        " from image 3." in two.transport_prompt
    )
    assert "image 4" not in two.transport_prompt.casefold()
    with pytest.raises(FluxHttpError, match="not distinct"):
        module._reference_request(
            png(64, 64, color=(15, 25, 35)),
            mask,
            ImageSize(width=64, height=64),
            binding,
            prompt="Improve local texture",
            seed=7,
            count=2,
            fixture_plan=TEST_FIXTURE_PLAN,
        )
    for count in (0, 4):
        with pytest.raises(FluxHttpError, match="outside the exercised bound"):
            module._reference_request(
                source,
                mask,
                ImageSize(width=64, height=64),
                binding,
                prompt="Improve local texture",
                seed=7,
                count=count,
                fixture_plan=TEST_FIXTURE_PLAN,
            )


def test_reference_fixture_plan_selects_four_variants_and_probe_pixels() -> None:
    import io

    from PIL import Image

    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize
    from image_correction.qualification_settings import QualificationFixturePlan

    document = TEST_FIXTURE_PLAN.model_dump(mode="json")
    document["reference_variants"].append(
        {
            "label": "quarter-turn",
            "transpose": "ROTATE_90",
            "role_description": "A rotated surface cue.",
            "subject": "turned source",
        }
    )
    document.update(
        allowed_transfers=["texture"],
        do_not_transfer=["logos"],
        cap_probe_fill=[4, 16, 64],
        preservation_text="Retain the background.",
        region_description="The selected surface.",
    )
    plan = QualificationFixturePlan.model_validate(document)
    request = module._reference_request(
        _asymmetric_png(),
        png(64, 64, color=255),
        ImageSize(width=64, height=64),
        SimpleNamespace(capabilities=_reference_capabilities(limit=4)),
        prompt="Change the surface.",
        seed=11,
        count=4,
        fixture_plan=plan,
    )
    assert len(request.references) == 4
    assert request.references[-1].subject == "turned source"
    assert request.references[-1].role_description == "A rotated surface cue."
    assert request.references[-1].allowed_transfers == ("texture",)
    assert request.references[-1].do_not_transfer == ("logos",)
    assert request.preservation[0].text == "Retain the background."
    assert request.regions[0].description == "The selected surface."
    with Image.open(
        io.BytesIO(module._reference_cap_probe_png(5, fill=plan.cap_probe_fill))
    ) as image:
        assert image.getpixel((0, 0)) == (4, 16, 64)


def test_reference_case_is_sent_through_the_owned_client_and_rebound(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CPU-only: exercises retention and re-verification of the ordered reference case."""

    from test_local_editor import image_payload

    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize
    from image_correction.editor_contracts import (
        EditorResult,
        EditorResultStatus,
        ImageRole,
        RawCandidateProvenance,
        reference_input_manifest,
    )
    from image_correction.flux_reference_prompt import compile_flux_reference_instruction

    resolved = load_runtime_settings(REFERENCE_PROFILE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None
    assert local.reference_evaluation_enabled is True and local.reference_hard_limit == 3
    source = _asymmetric_png()
    mask = png(64, 64, color=255)
    caps = _reference_capabilities()
    request = module._reference_request(
        source,
        mask,
        ImageSize(width=64, height=64),
        SimpleNamespace(capabilities=caps),
        prompt="Improve local texture",
        seed=7,
        count=3,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    candidate_bytes = png(64, 64, color=(40, 50, 60))
    candidate = image_payload("reference-candidate", ImageRole.CANDIDATE, candidate_bytes)

    def result(manifest: tuple[object, ...]) -> EditorResult:
        return EditorResult(
            request_id=request.request_id,
            capability_id=caps.capability_id,
            status=EditorResultStatus.COMPLETED,
            candidate=candidate,
            provenance=RawCandidateProvenance(
                provenance_id="flux-http-reference-provenance",
                request_id=request.request_id,
                capability_id=caps.capability_id,
                raw_candidate_image_id=candidate.descriptor.image_id,
                raw_candidate_sha256=candidate.descriptor.sha256,
                raw_candidate_byte_count=len(candidate_bytes),
                raw_candidate_retained=True,
                reference_inputs=manifest,
            ),
        )

    sent: list[str] = []

    class Client:
        def __init__(self, reply: EditorResult) -> None:
            self.reply = reply

        def edit(self, edit_request: object) -> EditorResult:
            sent.append(edit_request.request_id)
            return self.reply

    samples: list[object] = []
    monkeypatch.setattr(module, "_sample_owned", lambda *_a, **_k: samples.append(True))
    misses = module.OwnedSampleMisses.from_qualification(TEST_QUALIFICATION)
    process = SimpleNamespace(poll=lambda: None)
    # 64x64 references fit under the 1 MP listener cap, so they are sent unchanged.
    capped = module._capped_reference_request(request, local)
    assert capped.request == request and capped.max_pixels_per_reference == 1_048_576
    assert not any(record.downscaled for record in capped.records)
    reordered = tuple(reversed(reference_input_manifest(request)))
    with pytest.raises(FluxHttpError, match="ordered provenance"):
        module._exercise_reference_request(
            Client(
                result(
                    tuple(
                        item.model_copy(update={"order_index": index})
                        for index, item in enumerate(reordered)
                    )
                )
            ),
            capped,
            project_tmp,
            process,
            None,
            local,
            [],
            [],
            misses=misses,
            poll_seconds=0.01,
        )
    case = module._exercise_reference_request(
        Client(result(reference_input_manifest(request))),
        capped,
        project_tmp,
        process,
        None,
        local,
        [],
        [],
        misses=misses,
        poll_seconds=0.01,
    )
    assert sent == [request.request_id, request.request_id]
    assert case.reference_sha256s == tuple(
        item.image.descriptor.sha256 for item in request.references
    )
    assert request.transport_prompt is not None
    assert case.prompt_projection == "flux_reference_compact_v2"
    assert case.prompt_sha256 == hashlib.sha256(request.transport_prompt.encode()).hexdigest()
    assert case.prompt_characters == len(request.transport_prompt)
    assert case.max_pixels_per_reference == 1_048_576
    assert [item.sent_file for item in case.sent_references] == [
        f"reference-sent-{index}.png" for index in range(3)
    ]
    for item, original in zip(case.sent_references, request.references, strict=True):
        assert (project_tmp / item.original_file).read_bytes() == original.image.data
        assert (project_tmp / item.sent_file).read_bytes() == original.image.data
    # A request without its compact transport prompt is not the exercised case.
    with pytest.raises(FluxHttpError, match="ordered provenance"):
        module._exercise_reference_request(
            Client(result(reference_input_manifest(request))),
            module._CappedReferenceRequest(
                request.model_copy(update={"transport_prompt": None}),
                capped.originals,
                capped.records,
                capped.max_pixels_per_reference,
            ),
            project_tmp,
            process,
            None,
            local,
            [],
            [],
            misses=misses,
            poll_seconds=0.01,
        )
    assert (project_tmp / case.output_file).read_bytes() == candidate_bytes
    with pytest.raises(FluxHttpError, match="inconsistent"):
        module._CappedReferenceRequest(
            request, capped.originals, capped.records[:2], capped.max_pixels_per_reference
        )
    with pytest.raises(FluxHttpError, match="per-reference pixel cap"):
        module._capped_reference_request(
            request, local.model_copy(update={"max_pixels_per_reference": None})
        )
    binding = SimpleNamespace(
        capabilities=caps,
        source_sha256=hashlib.sha256(source).hexdigest(),
        batch_a_mask_sha256=hashlib.sha256(mask).hexdigest(),
        source_width=64,
        source_height=64,
    )
    monkeypatch.setattr(module, "resolve_project_path", lambda _root, path, **_kw: Path(path))
    module._validate_reference_case(resolved, binding, local, project_tmp, case)
    for update in (
        {"reference_sha256s": case.reference_sha256s[:2]},
        {"mask_sha256": "f" * 64},
        {"reference_sha256s": tuple(reversed(case.reference_sha256s))},
        {"image_sha256": "f" * 64},
    ):
        with pytest.raises(ValueError):
            module._validate_reference_case(
                resolved, binding, local, project_tmp, case.model_copy(update=update)
            )
    # WP3 QA item 6: a repeated reference digest, or the source itself as a reference,
    # would overstate the number of distinct references the route exercised.
    first = case.reference_sha256s[0]
    for duplicated in (
        (first, first, case.reference_sha256s[2]),
        (binding.source_sha256, *case.reference_sha256s[1:]),
    ):
        with pytest.raises(ValueError, match="identity changed"):
            module._validate_reference_case(
                resolved,
                binding,
                local,
                project_tmp,
                case.model_copy(update={"reference_sha256s": duplicated}),
            )
    # Decision 59: the case binds the listener's cap it ran under.
    with pytest.raises(ValueError, match="identity changed"):
        module._validate_reference_case(
            resolved,
            binding,
            local.model_copy(update={"max_pixels_per_reference": 262_144}),
            project_tmp,
            case,
        )

    # Non-default cap: every reference above it is downscaled before transport, and the
    # retained original and sent PNGs are re-verified against their records.
    small = local.model_copy(update={"max_pixels_per_reference": 1_024})
    downscaled = module._capped_reference_request(request, small)
    assert [(item.sent_width, item.sent_height) for item in downscaled.records] == [(32, 32)] * 3
    assert all(item.downscaled and item.max_pixels == 1_024 for item in downscaled.records)
    assert downscaled.request.transport_prompt is not None
    assert downscaled.request.transport_prompt == compile_flux_reference_instruction(
        downscaled.request.model_copy(update={"transport_prompt": None})
    )
    capped_dir = project_tmp / "capped"
    capped_dir.mkdir()
    sent.clear()
    small_case = module._exercise_reference_request(
        Client(result(reference_input_manifest(downscaled.request))),
        downscaled,
        capped_dir,
        process,
        None,
        small,
        [],
        [],
        misses=misses,
        poll_seconds=0.01,
    )
    assert small_case.reference_sha256s == tuple(item.sent_sha256 for item in downscaled.records)
    module._validate_reference_case(resolved, binding, small, capped_dir, small_case)
    # A sent geometry that is not the planned downscale of the source is refused.
    wrong_size = small_case.model_copy(
        update={
            "sent_references": tuple(
                item.model_copy(
                    update={"record": item.record.model_copy(update={"sent_width": 16})}
                )
                for item in small_case.sent_references
            )
        }
    )
    with pytest.raises(ValueError, match="geometry changed"):
        module._validate_reference_case(resolved, binding, small, capped_dir, wrong_size)
    # R2 WP12-B2d: a mixed set (only the second reference differs) is refused as well,
    # because every sent reference must equal the one planned size.
    first, _, third = small_case.sent_references
    mixed = small_case.model_copy(
        update={"sent_references": (first, wrong_size.sent_references[1], third)}
    )
    with pytest.raises(ValueError, match="geometry changed"):
        module._validate_reference_case(resolved, binding, small, capped_dir, mixed)
    (capped_dir / "reference-sent-1.png").write_bytes(png(32, 32, color=(1, 2, 3)))
    with pytest.raises((ValueError, OSError)):
        module._validate_reference_case(resolved, binding, small, capped_dir, small_case)


@pytest.mark.parametrize(
    ("side", "sent"),
    [
        # WP12-B2e (Codex medium): under the 1 MP cap but not a multiple of 16.
        (1_000, 992),
        # Over the cap and not a multiple (the C01/C13 fixture reference size).
        (1_254, 1_024),
    ],
)
def test_http_harness_sends_each_reference_at_the_size_multiple(
    project_root: Path, side: int, sent: int
) -> None:
    """The FLUX HTTP harness applies correction's decision-55 transform (WP12-B2e)."""

    import io

    from PIL import Image

    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize

    resolved = load_runtime_settings(REFERENCE_PROFILE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.source_size_multiple == 16
    image = Image.new("RGB", (side, side), (20, 40, 60))
    # An off-centre block, so every transposed reference derivation is distinct.
    image.paste((200, 30, 10), (0, 0, side // 3, side // 5))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    source = buffer.getvalue()
    request = module._reference_request(
        source,
        png(side, side, color=255),
        ImageSize(width=side, height=side),
        SimpleNamespace(capabilities=_reference_capabilities()),
        prompt="Improve local texture",
        seed=7,
        count=2,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    capped = module._capped_reference_request(request, local)
    assert [(item.sent_width, item.sent_height) for item in capped.records] == [(sent, sent)] * 2
    assert all(item.downscaled for item in capped.records)
    for reference, record in zip(capped.request.references, capped.records, strict=True):
        with Image.open(io.BytesIO(reference.image.data)) as decoded:
            assert decoded.size == (sent, sent)
        assert reference.image.descriptor.sha256 == record.sent_sha256
    # Non-default multiple: the same references are rounded to 64 instead.
    coarse = module._capped_reference_request(
        request, local.model_copy(update={"source_size_multiple": 64})
    )
    assert all(item.sent_width % 64 == 0 and item.sent_width <= sent for item in coarse.records)


def test_http_harness_uses_non_default_listener_aspect_tolerance(project_root: Path) -> None:
    """The private HTTP reference path reads the local listener's tolerance."""

    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize

    local = load_runtime_settings(REFERENCE_PROFILE, project_root).settings.editor.local_for_route(
        "flux2-klein"
    )
    assert local is not None
    size = ImageSize(width=1_024, height=992)
    request = module._reference_request(
        png(size.width, size.height, color=20),
        png(size.width, size.height, color=255),
        size,
        SimpleNamespace(capabilities=_reference_capabilities()),
        prompt="Improve local texture",
        seed=7,
        count=1,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    coarse = local.model_copy(
        update={"source_size_multiple": 64, "reference_max_aspect_error": 0.04}
    )
    capped = module._capped_reference_request(request, coarse)
    assert [(item.sent_width, item.sent_height) for item in capped.records] == [(1_024, 960)]
    with pytest.raises(FluxHttpError, match="cannot be brought under the cap"):
        module._capped_reference_request(
            request, coarse.model_copy(update={"reference_max_aspect_error": 0.02})
        )


def test_report_binds_reference_count_to_the_retained_case_and_route() -> None:
    reference_case = {
        "request_id": "flux-http-reference",
        "source_sha256": "6" * 64,
        "mask_sha256": "7" * 64,
        "reference_sha256s": ["a" * 64, "b" * 64, "c" * 64],
        "seed": 3,
        "output_file": "candidate-flux-http-reference.png",
        "provenance_file": "provenance-flux-http-reference.json",
        "image_sha256": "d" * 64,
        "provenance_sha256": "e" * 64,
        "byte_count": 64,
        "width": 64,
        "height": 64,
        "submitted_monotonic": 4.0,
        "completed_monotonic": 5.0,
        "raw_candidate_retained": True,
        "prompt_projection": "flux_reference_compact_v2",
        "prompt_sha256": "8" * 64,
        "prompt_characters": 900,
        "max_pixels_per_reference": 1_048_576,
        "reference_size_policy": "one_size",
        "sent_references": [
            {
                "order_index": index,
                "original_file": f"reference-original-{index}.png",
                "sent_file": f"reference-sent-{index}.png",
                "record": {
                    "reference_id": f"reference-{index}",
                    "original_image_id": f"reference-image-{index}",
                    "original_sha256": original * 64,
                    "original_width": 1536,
                    "original_height": 1024,
                    "original_byte_count": 4096,
                    "sent_image_id": f"reference-image-{index}-sent",
                    "sent_sha256": digest * 64,
                    "sent_width": 1248,
                    "sent_height": 832,
                    "sent_byte_count": 2048,
                    "max_pixels": 1_048_576,
                },
            }
            for index, (original, digest) in enumerate((("1", "a"), ("2", "b"), ("3", "c")))
        ],
    }
    refusal = {
        "request_id": "flux-http-reference-cap-probe",
        "status_code": 422,
        "code": "reference_too_large",
        "retryable": False,
        "reference_width": 1040,
        "reference_height": 1040,
        "max_pixels_per_reference": 1_048_576,
        "admission_unchanged": True,
    }
    valid = {
        **_report_payload(),
        "exercised_reference_count": 3,
        "reference_case": reference_case,
        "reference_cap_refusal": refusal,
        "scheduler_admitted": 3,
        "scheduler_completed": 3,
    }
    assert FluxHttpReport.model_validate(valid).exercised_reference_count == 3
    first_sent = reference_case["sent_references"][0]
    for changed in (
        {"exercised_reference_count": 2},
        {"scheduler_admitted": 2},
        {"reference_case": None},
        {"production_eligible": True, "evaluation_only": True},
        {"reference_case": {**reference_case, "completed_monotonic": 3.0}},
        {"reference_case": {**reference_case, "reference_sha256s": ["x" * 64]}},
        {"reference_case": {**reference_case, "prompt_projection": "edit_instruction_v06"}},
        {"reference_case": {**reference_case, "prompt_sha256": "short"}},
        {"reference_case": {**reference_case, "prompt_characters": 0}},
        {"schema_version": "0.2"},
        # R2 P4a (D3): the package and labels are the recorded identity's.
        {"schema_version": "0.4"},
        {"schema_version": "0.5"},
        {"package_id": "flux2-klein-4b-distilled-safetensors-snapshot-v1"},
        {
            "package_identity": safetensors_package_identity("flux2_klein_native_mask").model_dump(
                mode="json"
            )
        },
        # Decision 59: the refusal probe is present exactly with a reference case, at the
        # same cap, above it, and each sent record matches the case's ordered digests.
        {"reference_cap_refusal": None},
        {"reference_cap_refusal": {**refusal, "max_pixels_per_reference": 262_144}},
        {"reference_cap_refusal": {**refusal, "reference_width": 1024, "reference_height": 1024}},
        {"reference_cap_refusal": {**refusal, "code": "invalid_request"}},
        {"reference_case": {**reference_case, "max_pixels_per_reference": 262_144}},
        # Decision 447: the case records a known policy; none and an unknown one are refused.
        {"reference_case": {**reference_case, "reference_size_policy": "uniform"}},
        {"reference_case": {**reference_case, "reference_size_policy": None}},
        {
            "reference_case": {
                **reference_case,
                "sent_references": reference_case["sent_references"][1:],
            }
        },
        {
            "reference_case": {
                **reference_case,
                "sent_references": [
                    {**first_sent, "sent_file": "reference-sent-1.png"},
                    *reference_case["sent_references"][1:],
                ],
            }
        },
        {
            "reference_case": {
                **reference_case,
                "reference_sha256s": ["a" * 64, "c" * 64, "b" * 64],
            }
        },
    ):
        with pytest.raises(ValueError):
            FluxHttpReport.model_validate({**valid, **changed})
    no_references = {**_report_payload(), "reference_cap_refusal": refusal}
    with pytest.raises(ValueError, match="cap refusal"):
        FluxHttpReport.model_validate(no_references)
    production = FluxHttpReport.model_validate(
        {**_report_payload(), "production_eligible": True, "evaluation_only": False}
    )
    assert production.production_eligible is True


def test_reference_route_rejects_evidence_without_its_exercised_references(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.flux2_private_http as module

    resolved = load_runtime_settings(REFERENCE_PROFILE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.service is not None
    binding = SimpleNamespace(
        route_id="flux2-klein",
        managed_service_id="flux2-klein-editor",
        base_url="http://127.0.0.1:8101/v1",
        capabilities=SimpleNamespace(
            capability_id="flux2-native-mask-example",
            backend_id="flux2_klein_native_mask",
            provider_id="weellm_diffusers",
            model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
            model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
            runtime_revision=FLUX2_RUNTIME_REVISION,
        ),
        base_report_sha256=local.service.capability_evidence_sha256,
        service_report_sha256=local.service.concurrency_evidence_sha256,
        source_sha256="6" * 64,
        source_width=64,
        source_height=64,
        batch_a_mask_sha256="7" * 64,
        batch_b_mask_sha256="8" * 64,
    )
    payload = _report_payload()
    payload["base_report_sha256"] = binding.base_report_sha256
    payload["service_report_sha256"] = binding.service_report_sha256
    payload["configuration_sha256"] = configuration_sha256(resolved, binding)
    payload["implementation_sha256"] = "e" * 64
    monkeypatch.setattr(module, "implementation_sha256", lambda: "e" * 64)
    monkeypatch.setattr(module, "_wire_config_digests", lambda *_args: ("c" * 64, "d" * 64))
    monkeypatch.setattr(
        module,
        "_verified_evidence",
        lambda *_args, **_kwargs: (project_tmp / "report.json", json.dumps(payload).encode()),
    )
    with pytest.raises(FluxHttpError) as raised:
        validate_flux_http_report(resolved, binding)
    assert "identity or code changed" in str(raised.value.__cause__)
    # WP12-B2b QA P3-1: a bypassed diagnostic, or limits other than the profile's, are
    # refused before any identity check, whatever the file is called.
    for budget in (
        {**payload["memory_budget"], "check": "bypassed_diagnostic"},
        {**payload["memory_budget"], "vram_limit_mib": 7.0 * 1024 + 10},
        {**payload["memory_budget"], "ram_limit_bytes": 32 * 1024**3},
    ):
        raw = json.dumps({**payload, "memory_budget": budget}).encode()

        def verified(*_args: object, _raw: bytes = raw, **_kwargs: object) -> tuple[Path, bytes]:
            return project_tmp / "report.json", _raw

        monkeypatch.setattr(module, "_verified_evidence", verified)
        with pytest.raises(FluxHttpError) as raised:
            validate_flux_http_report(resolved, binding)
        assert "memory budget was not enforced" in str(raised.value.__cause__)


@pytest.mark.parametrize("count", [0, 1, 2, 3, 4])
def test_laptop_http_report_binds_exactly_two_exercised_references(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    """CPU mock contract: coherent report counts still need the exact configured count."""
    from test_private_flux_evaluation import _stubbed_reports

    import image_correction.flux2_private_http as module
    from image_correction.editor_contracts import RawCandidateProvenance, ReferenceInputProvenance
    from image_correction.private_flux_evaluation import load_flux_route_binding

    resolved = _load_laptop_reference_profile(project_root, LAPTOP_REFERENCE_BASES[1])
    local = resolved.settings.editor.local_services["flux2-klein"]
    route = resolved.settings.editor.services["flux2-klein"]
    assert local.reference_hard_limit == 2 and local.max_pixels_per_reference is not None
    # Stub only base/concurrency evidence (not the HTTP validator or its count/digest checks).
    _stubbed_reports(monkeypatch, resolved)
    binding = load_flux_route_binding(resolved, "flux2-klein")
    assert binding.capabilities.max_reference_images == 2

    payload = _report_payload()
    vram_limit, ram_limit = module._memory_limits(local, 10)
    capacity_digest, transport_digest = module._wire_config_digests(resolved, binding)
    payload.update(
        capability_id=binding.capabilities.capability_id,
        base_report_sha256=binding.base_report_sha256,
        service_report_sha256=binding.service_report_sha256,
        configuration_sha256=configuration_sha256(resolved, binding),
        implementation_sha256=implementation_sha256(),
        service_capacity_sha256=capacity_digest,
        transport_config_sha256=transport_digest,
        production_eligible=route.production_eligible,
        evaluation_only=route.evaluation_only,
        memory_budget={
            "check": "enforced",
            "vram_limit_mib": vram_limit,
            "ram_limit_bytes": ram_limit,
        },
    )
    for item, mask_sha256 in zip(
        payload["inputs"], (binding.batch_a_mask_sha256, binding.batch_b_mask_sha256), strict=True
    ):
        item.update(source_sha256=binding.source_sha256, mask_sha256=mask_sha256)

    def retain(
        request_id: str, reference_inputs: tuple[ReferenceInputProvenance, ...] = ()
    ) -> dict[str, Any]:
        image = png(64, 64, color=(3, 4, 5))
        digest = hashlib.sha256(image).hexdigest()
        output_file = f"candidate-{request_id}.png"
        provenance_file = f"provenance-{request_id}.json"
        (project_tmp / output_file).write_bytes(image)
        provenance = (
            RawCandidateProvenance(
                provenance_id=f"{request_id}-provenance",
                request_id=request_id,
                capability_id=binding.capabilities.capability_id,
                raw_candidate_image_id=f"{request_id}-candidate",
                raw_candidate_sha256=digest,
                raw_candidate_byte_count=len(image),
                raw_candidate_retained=True,
                reference_inputs=reference_inputs,
            )
            .model_dump_json()
            .encode()
        )
        (project_tmp / provenance_file).write_bytes(provenance)
        return {
            "request_id": request_id,
            "output_file": output_file,
            "provenance_file": provenance_file,
            "image_sha256": digest,
            "provenance_sha256": hashlib.sha256(provenance).hexdigest(),
            "byte_count": len(image),
            "width": 64,
            "height": 64,
            "raw_candidate_retained": True,
        }

    payload["candidates"] = [retain(request_id) for request_id in ("flux-http-a", "flux-http-b")]
    if count:
        sent_references = []
        reference_inputs = []
        for index in range(count):
            image = png(64, 64, color=(index, 20, 40))
            digest = hashlib.sha256(image).hexdigest()
            original_file = f"reference-original-{index}.png"
            sent_file = f"reference-sent-{index}.png"
            (project_tmp / original_file).write_bytes(image)
            (project_tmp / sent_file).write_bytes(image)
            reference_inputs.append(
                ReferenceInputProvenance(
                    order_index=index,
                    reference_id=f"reference-{index}",
                    image_id=f"image-{index}",
                    role="illustration",
                    sha256=digest,
                )
            )
            sent_references.append(
                {
                    "order_index": index,
                    "original_file": original_file,
                    "sent_file": sent_file,
                    "record": {
                        "reference_id": f"reference-{index}",
                        "original_image_id": f"image-{index}",
                        "original_sha256": digest,
                        "original_width": 64,
                        "original_height": 64,
                        "original_byte_count": len(image),
                        "sent_image_id": f"image-{index}",
                        "sent_sha256": digest,
                        "sent_width": 64,
                        "sent_height": 64,
                        "sent_byte_count": len(image),
                        "max_pixels": local.max_pixels_per_reference,
                    },
                }
            )
        payload.update(
            exercised_reference_count=count,
            scheduler_admitted=3,
            scheduler_completed=3,
            reference_case={
                **retain("flux-http-reference", tuple(reference_inputs)),
                "source_sha256": binding.source_sha256,
                "mask_sha256": binding.batch_a_mask_sha256,
                "reference_sha256s": [item.sha256 for item in reference_inputs],
                "seed": 3,
                "submitted_monotonic": 4.0,
                "completed_monotonic": 5.0,
                "prompt_projection": "flux_reference_compact_v2",
                "prompt_sha256": "8" * 64,
                "prompt_characters": 900,
                "max_pixels_per_reference": local.max_pixels_per_reference,
                "reference_size_policy": local.reference_size_policy,
                "sent_references": sent_references,
            },
            reference_cap_refusal={
                "request_id": "flux-http-reference-cap-probe",
                "status_code": 422,
                "code": "reference_too_large",
                "retryable": False,
                "reference_width": 1040,
                "reference_height": 1040,
                "max_pixels_per_reference": local.max_pixels_per_reference,
                "admission_unchanged": True,
            },
        )
    # Every count is internally coherent. The profile binding, rather than a malformed case
    # or stale package/configuration, must be what refuses a count different from two.
    assert FluxHttpReport.model_validate(payload).exercised_reference_count == count
    monkeypatch.setattr(
        module,
        "_verified_evidence",
        lambda *_args, **_kwargs: (project_tmp / "cpu-fixture.json", json.dumps(payload).encode()),
    )
    # Keep all test artifacts in scratch rather than the production runs/ evidence directory.
    monkeypatch.setattr(module, "resolve_project_path", lambda _root, path, **_kw: Path(path))
    if count == 2:
        assert validate_flux_http_report(resolved, binding).exercised_reference_count == 2
    else:
        with pytest.raises(FluxHttpError) as error:
            validate_flux_http_report(resolved, binding)
        assert "identity or code changed" in str(error.value.__cause__)


def test_marked_wp12b2b_diagnostics_are_refused(project_root: Path) -> None:
    """The three budget-bypassed WP12-B2b diagnostics carry the marker (when present)."""

    root = project_root / "runs" / "r2-wp12b2b"
    reports = sorted(
        root.glob(
            "diag-flux-http-reference-*/"
            "flux2-http-qualification.DIAGNOSTIC-budget-check-bypassed-never-bind.json"
        )
    )
    if not reports:
        pytest.skip("ignored WP12-B2b diagnostic runs are not present in this checkout")
    for path in reports:
        data = json.loads(path.read_bytes())
        assert data["memory_budget"]["check"] == "bypassed_diagnostic"
        with pytest.raises(ValueError):
            FluxHttpReport.model_validate(data)


def test_reference_cap_probe_requires_the_listener_refusal(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 59: one reference just above the cap must be refused, never resized."""

    import image_correction.flux2_private_http as module
    from image_correction.contracts import ImageSize

    resolved = load_runtime_settings(REFERENCE_PROFILE, project_root)
    local = resolved.settings.editor.local_for_route("flux2-klein")
    assert local is not None and local.max_pixels_per_reference == 1_048_576
    request = module._reference_request(
        _asymmetric_png(),
        png(64, 64, color=255),
        ImageSize(width=64, height=64),
        SimpleNamespace(capabilities=_reference_capabilities()),
        prompt="Improve local texture",
        seed=7,
        count=3,
        fixture_plan=TEST_FIXTURE_PLAN,
    )
    refused = httpx.Response(
        422,
        json={"error": {"code": "reference_too_large", "message": "x", "retryable": False}},
    )
    replies = [
        refused,
        httpx.Response(200, json={"accepted": True}),
        httpx.Response(422, text="not-json"),
        httpx.Response(
            422,
            json={"error": {"code": "invalid_request", "message": "x", "retryable": False}},
        ),
        httpx.Response(
            422,
            json={"error": {"code": "reference_too_large", "message": "x", "retryable": True}},
        ),
        httpx.Response(422, content=b"x" * 4_097),
        httpx.Response(422, json={"error": ["invalid"]}),
    ]
    bodies: list[bytes] = []
    real_client = httpx.Client

    def handler(sent_request: httpx.Request) -> httpx.Response:
        assert str(sent_request.url) == "http://127.0.0.1:8101/v1/edit"
        assert sent_request.headers["X-Editor-Contract-Version"] == "0.2"
        bodies.append(sent_request.read())
        return replies.pop(0)

    monkeypatch.setattr(
        module.httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    outcome = module._require_reference_cap_refusal(
        "http://127.0.0.1:8101/v1", request, local, 2.0, fixture_plan=TEST_FIXTURE_PLAN
    )
    # The smallest 16-multiple square above 1 MP: 1040 x 1040 = 1,081,600 pixels.
    assert (outcome.reference_width, outcome.reference_height) == (1040, 1040)
    assert outcome.max_pixels_per_reference == 1_048_576 and outcome.code == "reference_too_large"
    body = bodies[0]
    assert b'name="reference-0"' in body and b'name="reference-1"' not in body
    assert module.REFERENCE_CAP_PROBE_ID.encode() in body
    for _ in range(6):
        with pytest.raises(FluxHttpError):
            module._require_reference_cap_refusal(
                "http://127.0.0.1:8101/v1", request, local, 2.0, fixture_plan=TEST_FIXTURE_PLAN
            )
    # A smaller non-default cap moves the probe with it.
    replies.append(refused)
    smaller = local.model_copy(update={"max_pixels_per_reference": 262_144})
    probe = module._require_reference_cap_refusal(
        "http://127.0.0.1:8101/v1", request, smaller, 2.0, fixture_plan=TEST_FIXTURE_PLAN
    )
    assert (probe.reference_width, probe.reference_height) == (528, 528)
    for invalid in (
        local.model_copy(update={"max_pixels_per_reference": None}),
        local.model_copy(update={"max_image_pixels": 1_048_576}),
    ):
        with pytest.raises(FluxHttpError):
            module._require_reference_cap_refusal(
                "http://127.0.0.1:8101/v1", request, invalid, 2.0, fixture_plan=TEST_FIXTURE_PLAN
            )
    with pytest.raises(FluxHttpError, match="no reference route"):
        module._require_reference_cap_refusal(
            "http://127.0.0.1:8101/v1",
            request.model_copy(update={"references": ()}),
            local,
            2.0,
            fixture_plan=TEST_FIXTURE_PLAN,
        )


def test_settled_service_info_waits_for_bounded_idle_teardown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.flux2_private_http as module

    def info(completed: int, workers: int, resident: bool, cleaned: bool) -> dict[str, object]:
        return {
            "concurrency": {
                "completed": completed,
                "active_batches": 0,
                "queue_depth": 0,
                "worker_count": workers,
            },
            "model_resident": resident,
            "lifecycle": {"cleanup_verified": cleaned},
        }

    samples = [
        info(1, 1, True, False),
        info(2, 1, True, False),
        info(2, 0, False, True),
        info(2, 0, False, True),
    ]
    served: list[int] = []
    sleeps: list[float] = []
    clock = [100.0]

    def service_info(_url: str, _timeout: float) -> dict[str, object]:
        served.append(1)
        return samples[len(served) - 1]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(module, "_service_info", service_info)
    monkeypatch.setattr(module, "time", ModuleView(module.time, sleep=sleep))
    monkeypatch.setattr(module, "time", ModuleView(module.time, monotonic=lambda: clock[0]))
    settled = module._settled_service_info(
        "http://127.0.0.1:8101/v1",
        2,
        request_timeout=1.0,
        settle_seconds=10.0,
        poll_seconds=0.25,
    )
    assert settled is samples[2]
    assert sleeps == [0.25, 0.25]
    assert not module._service_settled(info(3, 0, False, True), 2)
    assert not module._service_settled({"concurrency": None}, 2)

    stuck = info(2, 1, True, False)
    served.clear()
    samples[:] = [stuck] * 50
    last = module._settled_service_info(
        "http://127.0.0.1:8101/v1",
        2,
        request_timeout=1.0,
        settle_seconds=1.0,
        poll_seconds=0.5,
    )
    assert last is stuck
    assert len(served) == 3


def test_service_settle_failures_name_each_unmet_idle_condition() -> None:
    import image_correction.flux2_private_http as module

    settled = {
        "concurrency": {"completed": 2, "active_batches": 0, "queue_depth": 0, "worker_count": 0},
        "model_resident": False,
        "lifecycle": {"cleanup_verified": True},
    }
    assert module.service_settle_failures(settled, 2) == ()
    busy = {
        "concurrency": {"completed": 1, "active_batches": 1, "queue_depth": 1, "worker_count": 1},
        "model_resident": True,
        "lifecycle": {"cleanup_verified": False},
    }
    assert module.service_settle_failures(busy, 2) == (
        "completed",
        "active_batches",
        "queue_depth",
        "worker_count",
        "model_resident",
        "cleanup_verified",
    )
    assert module.service_settle_failures({"concurrency": []}, 2) == ("service_info_shape",)
