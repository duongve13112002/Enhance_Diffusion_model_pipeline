"""CPU-only contracts for FLUX live-qualification boundaries."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from prompt_token_fakes import fake_contract

import image_correction.flux2_smoke as smoke
from image_correction.flux2_artifacts import Flux2ArtifactBundle
from image_correction.flux2_editor import (
    FLUX2_RUNTIME_REVISION,
    Flux2BackendConfig,
)
from image_correction.paths import ProjectPaths
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from image_correction.resource_settings import ResourceSettings
from tests.config_factories import (
    gguf_package_identity,
    make_flux2_backend_config,
    safetensors_package_identity,
)
from tests.support.precision import labelled_owner_marker
from tests.support.qualification import TEST_QUALIFICATION
from tests.support.resource_profiles import resource_block

FLUX_IDENTITY = gguf_package_identity("flux2_klein_native_mask")


def _resource_probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
    gib = 1 << 30
    return ResourceInventory(
        HostMemory(32 * gib, 24 * gib),
        (DeviceMemory(0, 8 * gib, 8 * gib),),
    )


def _backend(
    project_tmp: Path, *, source_max_side: int = 1024, source_max_pixels: int = 1_048_576
) -> Flux2BackendConfig:
    root = project_tmp / "root"
    for relative in ("models/components", "models/transformer.gguf", "models/text.gguf"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix:
            target.write_bytes(b"fixture")
        else:
            target.mkdir(exist_ok=True)
    return make_flux2_backend_config(
        prompt_max_tokens=512,
        project_root=root,
        component_snapshot_path=root / "models/components",
        transformer_gguf_path=root / "models/transformer.gguf",
        text_encoder_gguf_path=root / "models/text.gguf",
        device="cuda",
        dtype="bfloat16",
        allow_tf32=False,
        gpu_id=0,
        source_min_side=64,
        source_max_side=source_max_side,
        source_max_pixels=source_max_pixels,
        source_size_multiple=16,
        inference_steps=4,
        guidance_scale=8.0,
        strength=0.99,
        max_output_bytes=16_777_216,
        enable_vae_tiling=True,
        enable_vae_slicing=True,
        prefetch=True,
        cache_to_ram=False,
        vram_budget_bytes=5 << 28,
        vram_reserve_bytes=1 << 28,
        ram_budget_bytes=4 << 30,
    )


def _flux_resources(
    *, vram: int = 5 << 30, reserve: int = 1 << 30, ram: int = 16 << 30, cpu_threads: int = 1
) -> ResourceSettings:
    """The FLUX listener's ``resources`` (B3 bytes; the VRAM budget excludes the reserve)."""

    return ResourceSettings.model_validate(
        resource_block(
            (0,),
            vram=vram,
            reserve=reserve,
            ram=ram,
            cpu_threads=cpu_threads,
            cap="library_budget",
            release_proof="process_exit",
        )
    )


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (1, 2, 3)).save(buffer, format="PNG")
    return buffer.getvalue()


def _runtime() -> smoke.Flux2RuntimeIdentity:
    return smoke.Flux2RuntimeIdentity(
        provider_id="weellm_diffusers",
        runtime_revision=FLUX2_RUNTIME_REVISION,
        weellm_version="0.1.0",
        diffusers_version="0.41.0.dev0",
        torch_version="test",
        torch_cuda_version="test",
        gpu_id=0,
        gpu_name="test",
        gpu_memory_total_mib=8_192,
        driver_version="test",
    )


def _sample(used: int = 10) -> smoke.GpuSample:
    return smoke.GpuSample(
        index=0,
        name="test",
        memory_total_mib=8_192,
        memory_used_mib=used,
        driver_version="test",
    )


def _valid_evidence(
    plan: smoke.Flux2QualificationPlan,
) -> smoke.Flux2QualificationProcessEvidence:
    source = smoke._open_image(plan.source_path, "RGB")
    runtime = _runtime()
    cases: list[smoke.Flux2CaseEvidence] = []
    calls: list[smoke.Flux2CallEvidence] = []
    for call_index, names in enumerate(smoke._CASE_GROUPS):
        calls.append(
            smoke.Flux2CallEvidence(
                case_names=names,
                batch_size=len(names),
                native_list_inputs=True,
                single_pipeline_call=True,
                started_monotonic=float(call_index),
                ended_monotonic=float(call_index + 1),
            )
        )
        for name in names:
            mask = smoke._open_image(plan.masks[name], "L")
            candidate = source.copy()
            if name != "empty":
                changed = Image.new("RGB", source.size, (200, 20, 30))
                candidate.paste(changed, mask=mask)
            candidate_path = plan.output_directory / f"candidate-{name}.png"
            smoke._write_image(candidate_path, candidate)
            overall, inside, outside = smoke._difference_metrics(source, candidate, mask)
            cases.append(
                smoke.Flux2CaseEvidence(
                    name=name,
                    source_sha256=plan.source_sha256,
                    mask_sha256=smoke._sha256(plan.masks[name].read_bytes()),
                    output_sha256=smoke._sha256(candidate_path.read_bytes()),
                    output_file=candidate_path.name,
                    width=source.width,
                    height=source.height,
                    elapsed_seconds=0.25,
                    mean_absolute_error=overall,
                    inside_mask_mae=inside,
                    outside_mask_mae=outside,
                    raw_candidate_retained=True,
                    client_postprocessing="none",
                )
            )
    child = smoke.Flux2ChildEvidence(
        precision_owners=tuple(
            labelled_owner_marker(plan.backend.allow_tf32, "flux2_smoke", index + 1)
            for index in range(len(calls))
        ),
        runtime=runtime,
        cases=tuple(cases),
        calls=tuple(calls),
        inference_complete=True,
        core_unloaded=True,
    )
    return smoke.Flux2QualificationProcessEvidence(
        child=child,
        baseline_gpu=_sample(),
        peak_gpu_used_mib=20,
        after_gpu=_sample(),
        child_peak_rss_bytes=1,
        process_reaped=True,
        resource_returned=True,
        missed_gpu_samples=0,
    )


def _resolved(root: Path, *, source_max_side: int = 64, source_max_pixels: int = 4_096) -> object:
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="flux2_klein_native_mask",
        allow_tf32=False,
        device="cuda",
        request_deadline_seconds=2.0,
        worker_startup_timeout_seconds=3.0,
        end_to_end_deadline_seconds=5.0,
        source_max_side=source_max_side,
        source_max_pixels=source_max_pixels,
        max_prompt_characters=256,
        model_snapshot_path="models/components",
        transformer_gguf_path="models/transformer.gguf",
        text_encoder_gguf_path="models/text.gguf",
        resource_probe_timeout_seconds=1.0,
        resources=_flux_resources(),
        # The ``LocalEditorSettings`` views of that block.
        gpu_ids=(0,),
        vram_budget_bytes=5 << 30,
    )
    return SimpleNamespace(
        project_paths=ProjectPaths(root),
        settings=SimpleNamespace(
            editor=SimpleNamespace(local=local),
            qualification=TEST_QUALIFICATION,
        ),
    )


def _prepare_private_run(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[object, Path, Path, Flux2BackendConfig]:
    root = project_tmp / "root"
    runs = root / "runs"
    runs.mkdir(parents=True)
    source = runs / "input.png"
    source.write_bytes(_png(64, 64))
    output = runs / "private-output"
    # The 64x64 fixture source is exactly the profile's largest admitted geometry.
    backend = _backend(project_tmp, source_max_side=64, source_max_pixels=4_096)
    for path in (
        backend.component_snapshot_path,
        backend.transformer_gguf_path,
        backend.text_encoder_gguf_path,
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix:
            path.write_bytes(b"fixture")
        else:
            path.mkdir(exist_ok=True)
    monkeypatch.setattr(smoke, "verify_flux2_artifact_bundle", lambda *_args, **_kwargs: object())
    # Test double: the temporary root has no reviewed manifests, so the configured
    # package is the approved GGUF identity recomputed from the tracked manifest.
    monkeypatch.setattr(smoke, "_configured_identity", lambda *_args: FLUX_IDENTITY)
    monkeypatch.setattr(smoke, "_backend_config", lambda *_args, **_kwargs: backend)
    monkeypatch.setattr(smoke, "_process_config", lambda *_args, **_kwargs: object())
    return _resolved(root), source, output, backend


def test_flux_qualification_source_must_exercise_the_profile_geometry(
    project_tmp: Path,
) -> None:
    backend = _backend(project_tmp)
    _, width, height = smoke._normalize_source(_png(1024, 1024), backend)
    assert (width, height) == (1024, 1024)

    smaller = _backend(project_tmp, source_max_side=512, source_max_pixels=262_144)
    assert smoke._normalize_source(_png(512, 512), smaller)[1:] == (512, 512)
    with pytest.raises(smoke.Flux2QualificationError, match="within the profile geometry"):
        smoke._normalize_source(_png(528, 512), smaller)
    # A source below the profile ceiling would leave the admitted geometry unexercised.
    with pytest.raises(smoke.Flux2QualificationError, match="must reach the profile"):
        smoke._normalize_source(_png(512, 256), smaller)
    with pytest.raises(smoke.Flux2QualificationError, match="must reach the profile"):
        smoke._normalize_source(_png(512, 512), backend)


def test_flux_backend_geometry_is_bounded_by_the_schema_not_a_1mp_literal(
    project_tmp: Path,
) -> None:
    # R2 WP5 (N032): the list-of-PIL call path keeps 1536x1024 at its own geometry, so
    # the adapter admits it; the qualified envelope is enforced by the base evidence.
    admitted = _backend(project_tmp, source_max_side=1536, source_max_pixels=1_572_864)
    assert (admitted.source_max_side, admitted.source_max_pixels) == (1536, 1_572_864)
    # Decision 315: the profile chooses the geometry, so no source constant caps the side or the
    # pixel count; only the relations (min side, 16-multiple floor, pixels) are refused.
    large = _backend(project_tmp, source_max_side=8_208, source_max_pixels=67_108_865)
    assert (large.source_max_side, large.source_max_pixels) == (8_208, 67_108_865)
    with pytest.raises(ValueError, match="geometry"):
        _backend(project_tmp, source_max_side=32, source_max_pixels=1_572_864)
    with pytest.raises(ValueError, match="geometry"):
        _backend(project_tmp, source_max_side=1024, source_max_pixels=1_000)


def test_flux_launch_scopes_each_transient_child_to_one_pipeline_call(
    project_tmp: Path,
) -> None:
    backend = _backend(project_tmp)
    root = backend.project_root
    output = root / "runs" / "qualification"
    output.mkdir(parents=True)
    source = output / "source.png"
    source.write_bytes(_png(64, 64))
    masks = smoke._write_masks(output, 64, 64)
    plan = smoke.Flux2QualificationPlan(
        project_root=root,
        output_directory=output,
        source_path=source,
        source_sha256="a" * 64,
        masks=masks,
        prompt="change the editable region",
        backend=backend,
        timeout_seconds=60.0,
        qualification=TEST_QUALIFICATION,
    )

    singleton = smoke._launch_payload(plan, ("empty",))
    microbatch = smoke._launch_payload(plan, ("batch_a", "batch_b"))

    assert singleton["case_names"] == ["empty"]
    assert set(singleton["masks"]) == {"empty"}  # type: ignore[arg-type]
    assert microbatch["case_names"] == ["batch_a", "batch_b"]
    assert set(microbatch["masks"]) == {"batch_a", "batch_b"}  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="generation group"):
        smoke._launch_payload(plan, ("empty", "full"))


def test_flux_qualification_runs_editable_masks_before_empty_control() -> None:
    assert smoke._CASE_GROUPS == (
        ("full",),
        ("partial",),
        ("empty",),
        ("batch_a", "batch_b"),
    )


def test_flux_report_never_claims_production_or_pixel_exact() -> None:
    source_hash = "a" * 64
    cases = []
    for name, mae, inside, outside in (
        ("empty", 0.0, None, 0.0),
        ("full", 1.0, 1.0, None),
        ("partial", 1.0, 1.0, 0.0),
        ("batch_a", 1.0, 1.0, 0.0),
        ("batch_b", 1.0, 1.0, 0.0),
    ):
        cases.append(
            smoke.Flux2CaseEvidence(
                name=name,
                source_sha256=source_hash,
                mask_sha256="b" * 64,
                output_sha256="c" * 64,
                output_file=f"candidate-{name}.png",
                width=512,
                height=512,
                elapsed_seconds=1.0,
                mean_absolute_error=mae,
                inside_mask_mae=inside,
                outside_mask_mae=outside,
                raw_candidate_retained=True,
                client_postprocessing="none",
            )
        )
    gpu = smoke.GpuSample(
        index=0,
        name="test",
        memory_total_mib=8_192,
        memory_used_mib=10,
        driver_version="test",
    )
    report = smoke.Flux2QualificationReport(
        precision_owners=tuple(labelled_owner_marker(False, "flux2_smoke", i) for i in range(1, 5)),
        schema_version="0.1",
        evidence_type="gpu_live",
        test="flux2_native_mask_qualification",
        passed=True,
        production_capability_minted=False,
        backend_id="flux2_klein_native_mask",
        provider_id="weellm_diffusers",
        model_id="flux2-klein-4b-q4-k-m-qwen3-4b-q5-k-m",
        model_revision="e7b7dc27f91deacad38e78976d1f2b499d76a294",
        runtime_revision=FLUX2_RUNTIME_REVISION,
        artifact_manifest_sha256s=(
            "7319c7e1226218780b5dc529d570dfcf3b8e5a379a24e9e77174b19616335e4d",
            "3815af9bea1052fa3f4fff82b9c5848deed543074a0f5616cc1f459ac3e41e6f",
            "f316b8133d3b08f9bfbd30647fbd44b51d3f104929544fbc649cff0a81cc97bd",
        ),
        package_identity=FLUX_IDENTITY,
        implementation_sha256="d" * 64,
        config_sha256="e" * 64,
        resource_envelope={
            "host": {
                "total_bytes": 32 * (1 << 30),
                "available_bytes": 24 * (1 << 30),
                "requested_bytes": 16 * (1 << 30),
                "effective_bytes": 16 * (1 << 30),
                "worker_count": 1,
                "per_worker_bytes": 16 * (1 << 30),
            },
            "devices": (
                {
                    "device_id": 0,
                    "total_bytes": 8 * (1 << 30),
                    "available_bytes": 8 * (1 << 30),
                    "requested_bytes": 6 * (1 << 30),
                    "effective_bytes": 6 * (1 << 30),
                },
            ),
            "effective_device_vram_bytes": 6 * (1 << 30),
        },
        source_file="source.png",
        source_sha256=source_hash,
        source_width=512,
        source_height=512,
        mask_convention="white pixels identify editable source pixels",
        pixel_exact_supported=False,
        references_supported=False,
        raw_candidate_only=True,
        cases=tuple(cases),
        calls=(
            smoke.Flux2CallEvidence(
                case_names=("empty",),
                batch_size=1,
                native_list_inputs=True,
                single_pipeline_call=True,
                started_monotonic=1.0,
                ended_monotonic=2.0,
            ),
            smoke.Flux2CallEvidence(
                case_names=("full",),
                batch_size=1,
                native_list_inputs=True,
                single_pipeline_call=True,
                started_monotonic=3.0,
                ended_monotonic=4.0,
            ),
            smoke.Flux2CallEvidence(
                case_names=("partial",),
                batch_size=1,
                native_list_inputs=True,
                single_pipeline_call=True,
                started_monotonic=5.0,
                ended_monotonic=6.0,
            ),
            smoke.Flux2CallEvidence(
                case_names=("batch_a", "batch_b"),
                batch_size=2,
                native_list_inputs=True,
                single_pipeline_call=True,
                started_monotonic=7.0,
                ended_monotonic=8.0,
            ),
        ),
        compatible_two_item_microbatch_observed=True,
        service_concurrency_proven=False,
        baseline_gpu=gpu,
        peak_gpu_used_mib=100,
        after_gpu=gpu,
        child_peak_rss_bytes=1,
        process_reaped=True,
        resource_returned=True,
        process_teardown_complete=True,
        cloud_called=False,
        credential_loaded=False,
        qualification=TEST_QUALIFICATION,
    )

    assert report.production_capability_minted is False
    assert report.pixel_exact_supported is False
    assert report.service_concurrency_proven is False

    payload = report.model_dump(mode="python")
    for case in payload["cases"]:
        if case["name"] == "empty":
            case["mean_absolute_error"] = 13.0
    with pytest.raises(ValueError, match="empty-mask"):
        smoke.Flux2QualificationReport.model_validate(payload)
    payload = report.model_dump(mode="python")
    for case in payload["cases"]:
        if case["name"] == "full":
            case["mean_absolute_error"] = 0.0
    with pytest.raises(ValueError, match="full-mask"):
        smoke.Flux2QualificationReport.model_validate(payload)
    payload = report.model_dump(mode="python")
    payload["after_gpu"]["memory_used_mib"] = 100
    with pytest.raises(ValueError, match="VRAM"):
        smoke.Flux2QualificationReport.model_validate(payload)
    payload = report.model_dump(mode="python")
    payload["source_width"] = payload["source_height"] = 8_208
    for case in payload["cases"]:
        case["width"] = case["height"] = 8_208
    # Decision 315: the recorded source size echoes the profile's geometry, which has no source
    # ceiling, so 8,208 is a well-formed report; only the 16-pixel floor is refused.
    assert smoke.Flux2QualificationReport.model_validate(payload).source_width == 8_208
    payload["source_width"] = payload["source_height"] = 8
    for case in payload["cases"]:
        case["width"] = case["height"] = 8
    with pytest.raises(ValueError, match="greater than or equal to 16"):
        smoke.Flux2QualificationReport.model_validate(payload)
    # R2 P4a (D3): the labels and manifests are exactly the recorded package's.
    payload = report.model_dump(mode="python")
    payload["package_identity"] = safetensors_package_identity(
        "flux2_klein_native_mask"
    ).model_dump(mode="python")
    with pytest.raises(ValueError, match="served labels differ"):
        smoke.Flux2QualificationReport.model_validate(payload)
    payload = report.model_dump(mode="python")
    payload["artifact_manifest_sha256s"] = payload["artifact_manifest_sha256s"][:2]
    with pytest.raises(ValueError, match="manifests differ"):
        smoke.Flux2QualificationReport.model_validate(payload)


def test_qualification_signature_has_no_retired_license_acknowledgement() -> None:
    """User decision 2 (2026-09-24) removed the license-ambiguity acknowledgement."""

    import inspect

    parameters = inspect.signature(smoke.run_flux2_live_qualification).parameters
    assert "license_acknowledged" not in parameters


@pytest.mark.parametrize("prompt", [None, "   ", "12345"])
def test_flux_qualification_requires_bounded_explicit_prompt(prompt: str | None) -> None:
    local = SimpleNamespace(
        deployment_mode="managed_local",
        backend="flux2_klein_native_mask",
        device="cuda",
        max_prompt_characters=4,
    )
    resolved = SimpleNamespace(
        project_paths=SimpleNamespace(),
        settings=SimpleNamespace(
            editor=SimpleNamespace(local=local),
            qualification=TEST_QUALIFICATION,
        ),
    )

    with pytest.raises(smoke.Flux2QualificationError, match="requires a prompt"):
        smoke.run_flux2_live_qualification(
            resolved,
            "runs/source.png",
            "runs/out",
            prompt=prompt,
        )


def test_flux_run_writes_and_revalidates_private_evidence(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, source, output, _ = _prepare_private_run(project_tmp, monkeypatch)
    closed: list[bool] = []

    class Runner:
        teardown_complete = True

        def __init__(self, plan: smoke.Flux2QualificationPlan, _process: object) -> None:
            self.plan = plan

        def run(self) -> smoke.Flux2QualificationProcessEvidence:
            return _valid_evidence(self.plan)

        def close(self) -> None:
            closed.append(True)

    report = smoke.run_flux2_live_qualification(
        resolved,
        source,
        output,
        prompt="make the editable area red",
        runner_factory=Runner,  # type: ignore[arg-type]
        resource_inventory_probe=_resource_probe,
    )

    assert report.production_capability_minted is False
    assert report.service_concurrency_proven is False
    assert closed == [True]
    assert smoke.validate_flux2_qualification_report(resolved, output / smoke._REPORT)

    path = output / smoke._REPORT
    original = path.read_bytes()
    payload = report.model_dump(mode="json")
    for owner in payload["precision_owners"]:
        owner["policy"] = True
    smoke._write_new_bytes(output / "opposite-policy.json", json.dumps(payload).encode())
    with pytest.raises(smoke.Flux2QualificationError, match="ownership differs"):
        smoke.validate_flux2_qualification_report(resolved, output / "opposite-policy.json")
    assert path.read_bytes() == original

    # A profile limit above the exercised geometry is rejected even with current hashes.
    local = resolved.settings.editor.local  # type: ignore[attr-defined]
    for field, larger in (("source_max_side", 80), ("source_max_pixels", 4_097)):
        original = getattr(local, field)
        setattr(local, field, larger)
        with pytest.raises(smoke.Flux2QualificationError, match="exceeds the qualified base"):
            smoke.validate_flux2_qualification_report(resolved, output / smoke._REPORT)
        setattr(local, field, original)

    # R2 P4a (D3): GGUF evidence never qualifies a configured safetensors package.
    monkeypatch.setattr(
        smoke,
        "_configured_identity",
        lambda *_args: safetensors_package_identity("flux2_klein_native_mask"),
    )
    with pytest.raises(smoke.Flux2QualificationError, match="gguf evidence cannot qualify"):
        smoke.validate_flux2_qualification_report(resolved, output / smoke._REPORT)
    monkeypatch.setattr(smoke, "_configured_identity", lambda *_args: FLUX_IDENTITY)

    (output / "candidate-full.png").write_bytes(_png(64, 64))
    with pytest.raises(smoke.Flux2QualificationError, match="raw candidate evidence changed"):
        smoke.validate_flux2_qualification_report(resolved, output / smoke._REPORT)


@pytest.mark.parametrize("returned", [False, True])
def test_flux_run_fails_closed_for_runner_failure_or_resource_return(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, returned: bool
) -> None:
    resolved, source, output, _ = _prepare_private_run(project_tmp, monkeypatch)

    class Runner:
        teardown_complete = True

        def __init__(self, plan: smoke.Flux2QualificationPlan, _process: object) -> None:
            self.plan = plan

        def run(self) -> smoke.Flux2QualificationProcessEvidence:
            if not returned:
                raise RuntimeError("synthetic runner failure")
            evidence = _valid_evidence(self.plan)
            return smoke.Flux2QualificationProcessEvidence(
                child=evidence.child,
                baseline_gpu=evidence.baseline_gpu,
                peak_gpu_used_mib=evidence.peak_gpu_used_mib,
                after_gpu=evidence.after_gpu,
                child_peak_rss_bytes=evidence.child_peak_rss_bytes,
                process_reaped=evidence.process_reaped,
                resource_returned=False,
                missed_gpu_samples=0,
            )

        def close(self) -> None:
            return None

    with pytest.raises(smoke.Flux2QualificationError):
        smoke.run_flux2_live_qualification(
            resolved,
            source,
            output,
            prompt="make the editable area red",
            runner_factory=Runner,  # type: ignore[arg-type]
            resource_inventory_probe=_resource_probe,
        )

    failure = (output / smoke._FAILURE).read_text(encoding="utf-8")
    assert '"production_capability_minted": false' in failure


def test_flux_run_refuses_a_child_runtime_of_another_package(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a (D3): a streamed WeeLLM child never qualifies a safetensors package."""

    resolved, source, output, _ = _prepare_private_run(project_tmp, monkeypatch)
    monkeypatch.setattr(
        smoke,
        "_configured_identity",
        lambda *_args: safetensors_package_identity("flux2_klein_native_mask"),
    )

    class Runner:
        teardown_complete = True

        def __init__(self, plan: smoke.Flux2QualificationPlan, _process: object) -> None:
            self.plan = plan

        def run(self) -> smoke.Flux2QualificationProcessEvidence:
            return _valid_evidence(self.plan)

        def close(self) -> None:
            return None

    with pytest.raises(smoke.Flux2QualificationError, match="another runtime"):
        smoke.run_flux2_live_qualification(
            resolved,
            source,
            output,
            prompt="make the editable area red",
            runner_factory=Runner,  # type: ignore[arg-type]
            resource_inventory_probe=_resource_probe,
        )
    assert not (output / smoke._REPORT).exists()


def test_flux_child_runtime_identity_is_one_coherent_runtime() -> None:
    runtime = _runtime().model_dump(mode="python")
    materialized = {
        **runtime,
        "provider_id": "diffusers_local",
        "runtime_revision": smoke.SAFETENSORS_RUNTIME_REVISION,
        "weellm_version": None,
    }
    assert smoke.Flux2RuntimeIdentity.model_validate(materialized).weellm_version is None
    for changes in (
        {"weellm_version": "0.1.0"},
        {"runtime_revision": FLUX2_RUNTIME_REVISION},
        {"provider_id": "weellm_diffusers"},
    ):
        with pytest.raises(ValueError, match="inconsistent"):
            smoke.Flux2RuntimeIdentity.model_validate({**materialized, **changes})
    with pytest.raises(ValueError, match="inconsistent"):
        smoke.Flux2RuntimeIdentity.model_validate({**runtime, "weellm_version": None})


def test_flux_report_rejects_stale_implementation_and_invalid_truth_claims(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, source, output, _ = _prepare_private_run(project_tmp, monkeypatch)

    class Runner:
        teardown_complete = True

        def __init__(self, plan: smoke.Flux2QualificationPlan, _process: object) -> None:
            self.plan = plan

        def run(self) -> smoke.Flux2QualificationProcessEvidence:
            return _valid_evidence(self.plan)

        def close(self) -> None:
            return None

    report = smoke.run_flux2_live_qualification(
        resolved,
        source,
        output,
        prompt="make the editable area red",
        runner_factory=Runner,  # type: ignore[arg-type]
        resource_inventory_probe=_resource_probe,
    )
    monkeypatch.setattr(smoke, "_implementation_sha256", lambda: "f" * 64)
    with pytest.raises(smoke.Flux2QualificationError, match="report is stale"):
        smoke.validate_flux2_qualification_report(resolved, output / smoke._REPORT)

    payload = report.model_dump(mode="python")
    payload["cases"] = tuple(item for item in payload["cases"] if item["name"] != "full")
    with pytest.raises(ValueError, match="incomplete cases"):
        smoke.Flux2QualificationReport.model_validate(payload)


def test_flux_helpers_enforce_geometry_metrics_and_bounded_json(project_tmp: Path) -> None:
    source = Image.new("RGB", (64, 64), (0, 0, 0))
    candidate = Image.new("RGB", (64, 64), (10, 0, 0))
    empty = Image.new("L", (64, 64), 0)
    full = Image.new("L", (64, 64), 255)
    partial = Image.new("L", (64, 64), 0)
    partial.paste(255, (16, 16, 48, 48))

    assert smoke._difference_metrics(source, candidate, empty)[1] is None
    assert smoke._difference_metrics(source, candidate, full)[2] is None
    assert all(value is not None for value in smoke._difference_metrics(source, candidate, partial))
    with pytest.raises(ValueError, match="geometry"):
        smoke._difference_metrics(source, Image.new("RGB", (32, 32)), full)
    assert smoke._resources_returned(
        _sample(),
        _sample(74),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        _sample(),
        _sample(75),
        qualification=TEST_QUALIFICATION,
    )

    duplicate = project_tmp / "duplicate.json"
    duplicate.write_text('{"a": 1, "a": 2}', encoding="utf-8")
    with pytest.raises(smoke.Flux2QualificationError, match="evidence is invalid"):
        smoke._read_json(duplicate, smoke.GpuSample)
    huge = project_tmp / "huge.json"
    huge.write_bytes(b"x" * (smoke._MAX_REPORT_BYTES + 1))
    with pytest.raises(smoke.Flux2QualificationError, match="byte bound"):
        smoke._read_bounded(huge)


def test_flux_child_accepts_only_isolated_project_launch_and_writes_generation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project_tmp / "root"
    output = root / "runs" / "child"
    output.mkdir(parents=True)
    (root / ".venv").mkdir()
    backend = _backend(project_tmp)
    source = output / "source.png"
    source.write_bytes(_png(64, 64))
    masks = smoke._write_masks(output, 64, 64)
    plan = smoke.Flux2QualificationPlan(
        project_root=root,
        output_directory=output,
        source_path=source,
        source_sha256=smoke._sha256(source.read_bytes()),
        masks=masks,
        prompt="change",
        backend=backend,
        timeout_seconds=1.0,
        qualification=TEST_QUALIFICATION,
    )
    launch = output / "launch.json"
    smoke._write_new_json(launch, smoke._launch_payload(plan, ("batch_a", "batch_b")))

    class FakeBackend:
        unloaded = 0

        def __init__(self, _config: Flux2BackendConfig) -> None:
            return None

        def infer_raw_batch(self, items: tuple[object, ...]) -> tuple[Image.Image, ...]:
            return tuple(item.source.copy() for item in items)

        def unload(self) -> None:
            type(self).unloaded += 1

    monkeypatch.setattr(smoke, "Flux2KleinNativeMaskBackend", FakeBackend)
    monkeypatch.setattr(smoke, "_runtime_identity", lambda _config, _limit: _runtime())
    monkeypatch.setattr(smoke.sys, "platform", "win32")
    monkeypatch.setattr(smoke.sys, "prefix", str(root / ".venv"))
    monkeypatch.setattr(smoke.sys, "base_prefix", "outside-project")

    assert smoke._run_child(launch, parent_pid=1) == 0
    generated = smoke._read_json(
        output / smoke._generation_report_name(("batch_a", "batch_b")),
        smoke.Flux2GenerationEvidence,
    )
    assert generated.call.batch_size == 2
    assert FakeBackend.unloaded == 1

    payload = smoke._launch_payload(plan, ("empty",))
    payload["source_sha256"] = "0" * 64
    failed = output / "bad-launch.json"
    smoke._write_new_json(failed, payload)
    assert smoke._run_child(failed, parent_pid=1) == 1
    assert (output / smoke._generation_failure_name(None)).is_file()


def test_subprocess_runner_aggregates_synthetic_children_and_closes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project_tmp / "root"
    output = root / "runs" / "runner"
    output.mkdir(parents=True)
    backend = _backend(project_tmp)
    source = output / "source.png"
    source.write_bytes(_png(64, 64))
    plan = smoke.Flux2QualificationPlan(
        project_root=root,
        output_directory=output,
        source_path=source,
        source_sha256=smoke._sha256(source.read_bytes()),
        masks=smoke._write_masks(output, 64, 64),
        prompt="change",
        backend=backend,
        timeout_seconds=1.0,
        qualification=TEST_QUALIFICATION,
    )
    evidence = _valid_evidence(plan)
    generated = {
        call.case_names: smoke.Flux2GenerationEvidence(
            precision_owner=evidence.child.precision_owners[index],
            runtime=evidence.child.runtime,
            cases=tuple(item for item in evidence.child.cases if item.name in set(call.case_names)),
            call=call,
            inference_complete=True,
            core_unloaded=True,
        )
        for index, call in enumerate(evidence.child.calls)
    }
    runner = smoke.SubprocessFlux2QualificationRunner(
        plan,
        SimpleNamespace(shutdown_seconds=0.1, kill_seconds=0.1),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(smoke, "_gpu_sample", lambda _config: _sample())
    monkeypatch.setattr(
        runner,
        "_run_generation",
        lambda names, _baseline: (generated[names], [7], [_sample(12)], True, True),
    )

    actual = runner.run()

    assert actual.process_reaped is True
    assert actual.resource_returned is True
    assert actual.child.calls[-1].batch_size == 2
    assert runner.teardown_complete is True
    with pytest.raises(smoke.Flux2QualificationError, match="cannot be reused"):
        runner.run()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows atomic Job launcher only")
def test_flux_runner_failed_atomic_spawn_closes_job_and_log(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project_tmp / "root"
    output = root / "runs" / "failed-spawn"
    output.mkdir(parents=True)
    plan = smoke.Flux2QualificationPlan(
        project_root=root,
        output_directory=output,
        source_path=output / "source.png",
        source_sha256="0" * 64,
        masks={},
        prompt="change",
        backend=_backend(project_tmp),
        timeout_seconds=1.0,
        qualification=TEST_QUALIFICATION,
    )
    events: list[str] = []

    class Job:
        def spawn_project_python(self, **kwargs: object) -> None:
            assert kwargs["cleanup_timeout_seconds"] == pytest.approx(0.7)
            events.append("atomic_spawn_failed")
            raise RuntimeError("test-owned launch failure")

        def close(self) -> None:
            events.append("job_closed")

    monkeypatch.setattr(smoke, "WindowsJob", Job)
    monkeypatch.setattr(smoke, "_launch_payload", lambda *_a: {"schema_version": "0.1"})
    monkeypatch.setattr(
        smoke, "project_editor_python", lambda *_a: root / ".venv/Scripts/python.exe"
    )
    monkeypatch.setattr(smoke, "project_editor_environment", lambda *_a: {"TEMP": str(root)})
    monkeypatch.setattr(
        smoke.subprocess,
        "Popen",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unsafe Popen")),
    )
    runner = smoke.SubprocessFlux2QualificationRunner(
        plan,
        SimpleNamespace(shutdown_seconds=0.3, kill_seconds=0.4),  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimeError, match="test-owned launch failure"):
        runner._run_generation(("empty",), _sample())
    runner.close()
    assert events == ["atomic_spawn_failed", "job_closed"]
    assert runner.teardown_complete


def test_flux_backend_and_process_settings_are_complete_and_project_bound(
    project_tmp: Path,
) -> None:
    backend = _backend(project_tmp)
    settings = SimpleNamespace(
        prompt_contract=fake_contract(384),
        device="cuda",
        dtype="bfloat16",
        allow_tf32=False,
        gpu_ids=(0,),
        source_min_side=64,
        source_max_side=512,
        source_max_pixels=262_144,
        source_size_multiple=16,
        inference_steps=4,
        guidance_scale=8.0,
        strength=0.8,
        max_output_bytes=10_000,
        max_prompt_characters=1_024,
        enable_vae_tiling=True,
        enable_vae_slicing=True,
        weellm_prefetch=False,
        weellm_cache_to_ram=False,
        resources=_flux_resources(vram=5 << 28, reserve=1 << 28, ram=4 << 30),
        vram_budget_bytes=5 << 28,
        max_image_bytes=10_000,
        max_request_body_bytes=20_000,
        worker_max_frame_bytes=100_000,
        request_deadline_seconds=2.0,
        worker_startup_timeout_seconds=7.0,
        worker_memory_poll_seconds=0.037,
        worker_shutdown_seconds=0.5,
        worker_kill_seconds=0.5,
        worker_cpu_threads=1,
    )
    bundle = Flux2ArtifactBundle(
        backend.component_snapshot_path,
        backend.transformer_gguf_path,
        backend.text_encoder_gguf_path,
    )

    configured = smoke._backend_config(backend.project_root, bundle, settings)
    process = smoke._process_config(backend.project_root, configured, settings)

    assert configured.reference_evaluation_enabled is False
    assert configured.prompt_max_tokens == 384
    assert configured.max_prompt_characters == 1_024
    assert process.max_process_rss_bytes == int(4.0 * (1 << 30))
    assert process.startup_timeout_seconds == 7.0
    assert process.request_timeout_seconds == 2.0
    settings.gpu_ids = ()
    with pytest.raises(smoke.Flux2QualificationError, match="settings are incomplete"):
        smoke._backend_config(backend.project_root, bundle, settings)


def test_flux_cli_and_platform_helpers_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke.sys, "platform", "linux")
    assert smoke._creation_flags() == 0
    monkeypatch.setattr(smoke.sys, "platform", "win32")
    monkeypatch.delattr(smoke.subprocess, "CREATE_NO_WINDOW", raising=False)
    with pytest.raises(smoke.Flux2QualificationError, match="hidden child launch"):
        smoke._creation_flags()
    monkeypatch.setattr(smoke.sys, "argv", ["flux2_smoke"])
    assert smoke.main() == 2
    monkeypatch.setattr(smoke, "_run_child", lambda _launch, _parent: 0)
    monkeypatch.setattr(
        smoke.sys,
        "argv",
        ["flux2_smoke", "--qualification-child", "--parent-pid", "1", "--launch", "runs/x.json"],
    )
    monkeypatch.delenv(PARENT_PACKAGE_ROOT, raising=False)
    assert smoke.main() == 2
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    assert smoke.main() == 0
