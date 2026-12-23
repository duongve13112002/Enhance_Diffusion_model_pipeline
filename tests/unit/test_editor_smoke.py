"""CPU-only tests for truthful SDXL qualification evidence."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from PIL import Image

import image_correction.editor_smoke as smoke_module
from image_correction.config import load_runtime_settings
from image_correction.editor_contracts import ConcurrencyMode, MaskTransport
from image_correction.editor_smoke import (
    EditorLiveSmokeError,
    GpuBoardSample,
    GpuRuntimeIdentity,
    QualificationCallEvidence,
    QualificationCaseEvidence,
    QualificationChildEvidence,
    QualificationProcessEvidence,
    SdxlRuntimeIdentity,
    load_sdxl_editor_capabilities,
    run_sdxl_editor_live_smoke,
)
from image_correction.local_editor import (
    SdxlBackendConfig,
    SdxlDiffusersBackend,
    SdxlRawInferenceItem,
)
from image_correction.paths import ProjectPaths
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.config_factories import make_sdxl_backend_config
from tests.support.precision import labelled_owner_marker
from tests.support.qualification import TEST_QUALIFICATION


def _resource_probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
    gib = 1 << 30
    return ResourceInventory(
        HostMemory(32 * gib, 24 * gib),
        (DeviceMemory(0, 8 * gib, 8 * gib),),
    )


def test_qualification_windows_spawn_failure_has_no_unowned_fallback(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[bool] = []

    class FailedJob:
        def spawn_project_python(self, **kwargs: object) -> None:
            assert kwargs["cleanup_timeout_seconds"] == 0.7
            assert kwargs["stdin"] == smoke_module.subprocess.DEVNULL
            assert kwargs["stdout"] == smoke_module.subprocess.DEVNULL
            raise OSError("test-owned qualification launch failure")

        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(smoke_module.sys, "platform", "win32")
    monkeypatch.setattr(smoke_module, "WindowsJob", FailedJob)
    monkeypatch.setattr(smoke_module, "_creation_flags", lambda: 0)
    monkeypatch.setattr(smoke_module, "_launch_payload", lambda _plan: {})
    monkeypatch.setattr(smoke_module, "_gpu_board_samples", lambda _backend: ())
    executable = project_root / ".venv/Scripts/python.exe"
    monkeypatch.setattr(smoke_module, "project_editor_python", lambda _root: executable)
    monkeypatch.setattr(smoke_module, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(
        smoke_module.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("unowned qualification Popen fallback"),
    )
    plan = SimpleNamespace(
        output_directory=project_tmp,
        project_root=project_root,
        timeout_seconds=1.0,
        qualification=TEST_QUALIFICATION,
    )
    process_config = SimpleNamespace(
        backend=SimpleNamespace(device="cpu", gpu_id=None),
        shutdown_seconds=0.2,
        kill_seconds=0.7,
    )
    runner = smoke_module.SubprocessQualificationRunner(plan, process_config)
    with pytest.raises(OSError, match="qualification launch failure"):
        runner.run()
    assert closed == [True] and runner.teardown_complete


def test_qualification_close_failure_still_attempts_job_and_log_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class FaultOwnedProcess:
        def close(self) -> None:
            events.append("process")
            if events.count("process") == 1:
                raise OSError("test-owned process close failure")

        def wait(self, timeout: float) -> int:
            assert timeout == 0.7
            return 1

    class FaultJob:
        def close(self) -> None:
            events.append("job")

    monkeypatch.setattr(smoke_module, "WindowsOwnedProcess", FaultOwnedProcess)
    runner = smoke_module.SubprocessQualificationRunner(
        SimpleNamespace(), SimpleNamespace(kill_seconds=0.7, shutdown_seconds=0.2)
    )
    owned = FaultOwnedProcess()
    log = io.BytesIO()
    runner._process = owned
    runner._job = FaultJob()
    runner._log = log
    with pytest.raises(OSError, match="process close failure"):
        runner.close()
    assert events == ["process", "job"]
    assert log.closed and runner._log is None and runner._job is None
    assert runner._process is owned and not runner.teardown_complete
    runner.close()
    assert events == ["process", "job", "process"]
    assert runner.teardown_complete


def _png(path: Path, *, size: tuple[int, int] = (64, 80), color: tuple[int, int, int]) -> None:
    Image.new("RGB", size, color).save(path, format="PNG")


def _resolved(project_tmp: Path) -> tuple[object, Path]:
    runs = project_tmp / "runs"
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    runs.mkdir(parents=True)
    snapshot.mkdir(parents=True)
    repository_root = Path(__file__).resolve().parents[2]
    local = load_runtime_settings("configs/dev.yaml", repository_root).settings.editor.local
    assert local is not None
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(project_tmp),
        settings=SimpleNamespace(
            editor=SimpleNamespace(local=local),
            qualification=TEST_QUALIFICATION,
        ),
    )
    return resolved, snapshot


def _runtime() -> SdxlRuntimeIdentity:
    return SdxlRuntimeIdentity(
        diffusers_version="0.41.0.dev0",
        torch_version="2.9.1+cu128",
        torch_cuda_version="12.8",
        device="cuda",
        dtype="float16",
        gpu_ids=(0,),
        gpu_devices=(
            GpuRuntimeIdentity(
                index=0,
                name="Test GPU",
                memory_total_mib=24_576,
                driver_version="999.1",
            ),
        ),
    )


def test_qualification_captures_runtime_identity_before_backend_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    identity = _runtime()
    backend_instance = object()

    def runtime_identity(_config: SdxlBackendConfig, max_missed: int) -> SdxlRuntimeIdentity:
        assert max_missed == 3
        events.append("identity")
        return identity

    def backend_factory(_config: SdxlBackendConfig) -> object:
        events.append("load")
        return backend_instance

    monkeypatch.setattr(smoke_module, "_runtime_identity", runtime_identity)
    monkeypatch.setattr(smoke_module, "SdxlDiffusersBackend", backend_factory)

    actual_identity, actual_backend = smoke_module._initialize_qualification_backend(
        cast(SdxlBackendConfig, object()), 3
    )

    assert events == ["identity", "load"]
    assert actual_identity is identity
    assert actual_backend is backend_instance


class FakeRunner:
    instances: ClassVar[list[FakeRunner]] = []
    failure: ClassVar[BaseException | None] = None
    resources_returned: ClassVar[bool] = True

    def __init__(self, plan: Any, _process_config: Any) -> None:
        self.plan = plan
        self.closed = False
        self.observed_size: tuple[int, int] | None = None
        self.instances.append(self)

    @property
    def teardown_complete(self) -> bool:
        return self.closed

    def run(self) -> QualificationProcessEvidence:
        if self.failure is not None:
            raise self.failure
        source = Image.open(self.plan.source_path).convert("RGB")
        self.observed_size = source.size
        cases: list[QualificationCaseEvidence] = []
        calls: list[QualificationCallEvidence] = []
        groups = (("empty",), ("full",), ("partial",), ("batch_a", "batch_b"))
        for group_index, names in enumerate(groups):
            calls.append(
                QualificationCallEvidence(
                    case_names=names,
                    batch_size=len(names),
                    native_list_inputs=True,
                    single_pipeline_call=True,
                    started_monotonic=float(group_index + 1),
                    ended_monotonic=float(group_index + 2),
                )
            )
            for name in names:
                mask = Image.open(self.plan.masks[name]).convert("L")
                candidate = source.copy()
                if name == "full":
                    candidate = Image.new("RGB", source.size, (90, 100, 110))
                elif name != "empty":
                    changed = Image.new("RGB", source.size, (90, 100, 110))
                    candidate.paste(changed, mask=mask)
                candidate_path = self.plan.output_directory / f"candidate-{name}.png"
                candidate.save(candidate_path, format="PNG")
                overall, inside, outside = smoke_module._difference_metrics(source, candidate, mask)
                cases.append(
                    QualificationCaseEvidence.model_validate(
                        {
                            "name": name,
                            "source_sha256": self.plan.source_sha256,
                            "mask_sha256": hashlib.sha256(
                                self.plan.masks[name].read_bytes()
                            ).hexdigest(),
                            "output_sha256": hashlib.sha256(
                                candidate_path.read_bytes()
                            ).hexdigest(),
                            "output_file": candidate_path.name,
                            "width": source.width,
                            "height": source.height,
                            "elapsed_seconds": 1.0,
                            "mean_absolute_error": overall,
                            "inside_mask_mae": inside,
                            "outside_mask_mae": outside,
                            "raw_candidate_retained": True,
                        }
                    )
                )
        child = QualificationChildEvidence(
            precision_owner=labelled_owner_marker(self.plan.backend.allow_tf32, "editor_smoke"),
            runtime=_runtime(),
            cases=tuple(cases),
            calls=tuple(calls),
            inference_complete=True,
        )
        baseline = (
            GpuBoardSample(
                index=0,
                name="Test GPU",
                memory_total_mib=24_576,
                memory_used_mib=100,
                driver_version="999.1",
            ),
        )
        after = (
            GpuBoardSample(
                index=0,
                name="Test GPU",
                memory_total_mib=24_576,
                memory_used_mib=120,
                driver_version="999.1",
            ),
        )
        return QualificationProcessEvidence(
            child=child,
            baseline_board_gpu=baseline,
            peak_board_used_mib=(5_000,),
            after_board_gpu=after,
            child_peak_rss_bytes=8_000_000_000,
            child_rss_after_bytes=None,
            process_reaped=True,
            resource_returned=self.resources_returned,
            missed_board_samples=0,
        )

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _reset_fake_runner() -> None:
    FakeRunner.instances.clear()
    FakeRunner.failure = None
    FakeRunner.resources_returned = True


def _successful_run(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, *, output_name: str = "qualification"
) -> tuple[object, Path, SdxlRuntimeIdentity]:
    resolved, snapshot = _resolved(project_tmp)
    source = project_tmp / "runs" / "source-fixture.png"
    _png(source, color=(10, 20, 30))
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )
    monkeypatch.setattr(smoke_module, "load_sdxl_editor_capabilities", lambda *_a, **_k: object())
    result = run_sdxl_editor_live_smoke(
        resolved,
        source,
        project_tmp / "runs" / output_name,
        runner_factory=FakeRunner,
        resource_inventory_probe=_resource_probe,
    )
    assert result.passed and result.case_count == 5
    return resolved, project_tmp / "runs" / output_name, _runtime()


def test_live_qualification_uses_exact_source_size_masks_hashes_and_list_batch(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _resolved_value, output, _identity = _successful_run(project_tmp, monkeypatch)
    report = json.loads((output / "sdxl-editor-qualification.json").read_bytes())

    assert FakeRunner.instances[0].observed_size == (64, 80)
    assert FakeRunner.instances[0].closed
    assert report["source_width"] == 64 and report["source_height"] == 80
    assert report["compatible_two_item_list_batch_observed"] is True
    assert [call["batch_size"] for call in report["calls"]] == [1, 1, 1, 2]
    assert set(Image.open(output / "mask-empty.png").get_flattened_data()) == {0}
    assert set(Image.open(output / "mask-full.png").get_flattened_data()) == {255}
    assert set(Image.open(output / "mask-partial.png").get_flattened_data()) == {0, 255}
    for case in report["cases"]:
        assert (
            hashlib.sha256((output / case["output_file"]).read_bytes()).hexdigest()
            == case["output_sha256"]
        )


def test_only_same_runtime_report_mints_bound_capabilities(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    capabilities = original_loader(
        resolved,
        output / "sdxl-editor-qualification.json",
        runtime_identity_provider=lambda _config: identity,
    )

    assert capabilities.mask_transport is MaskTransport.NATIVE_MASK
    assert capabilities.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert capabilities.max_concurrent_requests == 1
    assert capabilities.mask_execution_evidence is not None
    assert capabilities.concurrency_evidence is None
    assert (
        capabilities.mask_execution_evidence.binding.report_sha256
        == hashlib.sha256((output / "sdxl-editor-qualification.json").read_bytes()).hexdigest()
    )


@pytest.mark.parametrize("key", list(TEST_QUALIFICATION.model_fields))
def test_capability_loader_refuses_each_changed_profile_criterion(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    settings = cast(Any, resolved).settings
    # A numeric criterion moves by one; the structured fixture plan changes one of its own fields.
    plan = TEST_QUALIFICATION.fixture_plan
    changed = (
        plan.model_copy(update={"max_concurrent_rounds": plan.max_concurrent_rounds + 1})
        if key == "fixture_plan"
        else getattr(TEST_QUALIFICATION, key) + 1
    )
    settings.qualification = TEST_QUALIFICATION.model_copy(update={key: changed})
    with pytest.raises(EditorLiveSmokeError, match="criteria differ"):
        original_loader(
            resolved,
            output / "sdxl-editor-qualification.json",
            runtime_identity_provider=lambda _config: identity,
        )


def test_qualification_owner_cannot_substitute_configured_policy(project_tmp, monkeypatch):
    original_loader = load_sdxl_editor_capabilities
    resolved, output, _identity = _successful_run(project_tmp, monkeypatch)
    snapshot = project_tmp / "models/editors/snapshot"
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )
    path = output / "sdxl-editor-qualification.json"
    payload = json.loads(path.read_bytes())
    payload["precision_owner"]["policy"] = True
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(EditorLiveSmokeError, match="ownership differs"):
        original_loader(
            resolved,
            path,
            runtime_identity_provider=lambda _config: pytest.fail("Runtime probed before binding"),
        )


def test_capability_loader_decodes_hash_verified_bytes_without_path_reopen(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )
    monkeypatch.setattr(
        smoke_module,
        "_open_image",
        lambda *_args, **_kwargs: pytest.fail("capability loading must not reopen image paths"),
    )

    capabilities = original_loader(
        resolved,
        output / "sdxl-editor-qualification.json",
        runtime_identity_provider=lambda _config: identity,
    )

    assert capabilities.mask_execution_evidence is not None


def test_stable_bounded_reader_rejects_oversize_replacement_before_open(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = project_tmp / "runs" / "bounded-candidate.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"small")
    original_open = Path.open
    replaced = False

    def replacing_open(self: Path, *args: object, **kwargs: object):
        nonlocal replaced
        if self == path and not replaced:
            replaced = True
            self.write_bytes(b"x" * 33)
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", replacing_open)
    with pytest.raises(ValueError, match="bounded file"):
        smoke_module._read_stable_bounded(path, 32)


def test_missing_report_never_mints_capabilities(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, snapshot = _resolved(project_tmp)
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError):
        load_sdxl_editor_capabilities(
            resolved,
            project_tmp / "runs" / "missing.json",
            runtime_identity_provider=lambda _config: _runtime(),
        )


def test_changed_editor_core_invalidates_the_immutable_v4_base_evidence() -> None:
    old_report = "bbba7a759776c964553401381c7c76848a3dffd1edbbd28b7f7c941667791265"
    current = smoke_module._implementation_sha256()

    assert current != old_report
    assert not smoke_module._base_implementation_is_current(old_report)
    assert smoke_module._base_implementation_is_current(current)
    assert not smoke_module._base_implementation_is_current("f" * 64)


def test_child_evidence_is_serialized_before_cache_cleanup_failure(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _resolved_value, output, _identity = _successful_run(
        project_tmp, monkeypatch, output_name="cleanup-source"
    )
    report = json.loads((output / "sdxl-editor-qualification.json").read_bytes())
    evidence = QualificationChildEvidence.model_validate(
        {
            "precision_owner": report["precision_owner"],
            "runtime": report["runtime"],
            "cases": report["cases"],
            "calls": report["calls"],
            "inference_complete": True,
        }
    )
    target = project_tmp / "runs" / "cleanup-reconstruction"
    target.mkdir()

    def fail_cache_cleanup() -> None:
        raise RuntimeError("sensitive driver detail must not be persisted")

    smoke_module._persist_child_evidence_then_release(target, evidence, fail_cache_cleanup)

    restored = smoke_module._read_json_new_contract(
        target / "sdxl-editor-qualification-child.json",
        QualificationChildEvidence,
    )
    failure = json.loads((target / "sdxl-editor-qualification-child-failure.json").read_bytes())
    assert restored == evidence
    assert failure["failure_code"] == "cache_cleanup_failed"
    assert failure["qualification_invalidated"] is False
    assert failure["exception_message_recorded"] is False
    assert "sensitive" not in json.dumps(failure)


@pytest.mark.parametrize("mutation", ["runtime", "partial", "candidate", "mask"])
def test_stale_partial_or_changed_evidence_never_mints_capabilities(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    original_loader = load_sdxl_editor_capabilities
    resolved, output, identity = _successful_run(project_tmp, monkeypatch)
    report_path = output / "sdxl-editor-qualification.json"
    if mutation in {"runtime", "partial"}:
        payload = json.loads(report_path.read_bytes())
        if mutation == "runtime":
            payload["runtime"]["torch_version"] = "different"
        else:
            payload["cases"] = payload["cases"][:-1]
        report_path.write_text(json.dumps(payload), encoding="utf-8")
    elif mutation == "candidate":
        (output / "candidate-empty.png").write_bytes(b"changed")
    else:
        (output / "mask-partial.png").write_bytes(b"changed")
    snapshot = project_tmp / "models" / "editors" / "snapshot"
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    with pytest.raises(EditorLiveSmokeError):
        original_loader(
            resolved,
            report_path,
            runtime_identity_provider=lambda _config: identity,
        )


@pytest.mark.parametrize("failure", [TimeoutError("timeout"), KeyboardInterrupt()])
def test_failure_timeout_and_cancel_close_runner_without_capability(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    resolved, snapshot = _resolved(project_tmp)
    source = project_tmp / "runs" / "source-fixture.png"
    _png(source, color=(10, 20, 30))
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )
    minted: list[object] = []
    monkeypatch.setattr(
        smoke_module, "load_sdxl_editor_capabilities", lambda *_a, **_k: minted.append(object())
    )
    FakeRunner.failure = failure
    output = project_tmp / "runs" / "failed"

    with pytest.raises((EditorLiveSmokeError, KeyboardInterrupt)):
        run_sdxl_editor_live_smoke(
            resolved,
            source,
            output,
            runner_factory=FakeRunner,
            resource_inventory_probe=_resource_probe,
        )

    assert FakeRunner.instances[0].closed and not minted
    failure_report = json.loads((output / "sdxl-editor-qualification-failure.json").read_bytes())
    assert failure_report["process_teardown_complete"] is True
    assert not (output / "sdxl-editor-qualification.json").exists()


def test_resource_non_return_rejects_success_report(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, snapshot = _resolved(project_tmp)
    source = project_tmp / "runs" / "source-fixture.png"
    _png(source, color=(10, 20, 30))
    monkeypatch.setattr(
        smoke_module, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )
    FakeRunner.resources_returned = False
    output = project_tmp / "runs" / "resource-failure"

    with pytest.raises(EditorLiveSmokeError):
        run_sdxl_editor_live_smoke(
            resolved,
            source,
            output,
            runner_factory=FakeRunner,
            resource_inventory_probe=_resource_probe,
        )
    assert FakeRunner.instances[0].closed
    assert not (output / "sdxl-editor-qualification.json").exists()


def test_capability_free_raw_core_makes_one_native_list_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = project_tmp / "models" / "snapshot"
    snapshot.mkdir(parents=True)
    from image_correction import editor_artifacts

    monkeypatch.setattr(
        editor_artifacts, "verify_sdxl_inpaint_snapshot", lambda _paths, **_precision: snapshot
    )

    calls: list[dict[str, object]] = []

    class Generator:
        def __init__(self, device: str) -> None:
            self.device = device

        def manual_seed(self, seed: int) -> Generator:
            return self

    class Pipeline:
        vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)

        def to(self, _device: str) -> None:
            return None

        def __call__(self, **kwargs: object) -> object:
            calls.append(kwargs)
            images = kwargs["image"]
            assert isinstance(images, (list, tuple))
            return SimpleNamespace(images=list(images))

    from tests.support.precision import precision_backends

    torch = SimpleNamespace(
        backends=precision_backends(),
        float32=object(),
        Generator=Generator,
        cuda=SimpleNamespace(empty_cache=lambda: None, OutOfMemoryError=RuntimeError),
    )
    backend = SdxlDiffusersBackend(
        make_sdxl_backend_config(
            allow_tf32=False,
            weights_variant="fp16",
            artifact_manifest_path=(
                "./configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json"
            ),
            artifact_manifest_sha256=(
                "df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"
            ),
            project_root=project_tmp,
            snapshot_path=snapshot,
            device="cpu",
            dtype="float32",
            gpu_id=None,
            source_min_side=8,
            source_max_side=128,
            source_max_pixels=16_384,
            source_size_multiple=8,
            inference_steps=2,
            guidance_scale=1.0,
            strength=0.9,
            max_output_bytes=1_000_000,
            enable_model_cpu_offload=False,
            enable_vae_tiling=False,
            enable_vae_slicing=False,
        ),
        pipeline_loader=lambda *_a, **_k: Pipeline(),
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    source = Image.new("RGB", (64, 80), (1, 2, 3))
    mask = Image.new("L", source.size, 255)

    outputs = backend.infer_raw_batch(
        (
            SdxlRawInferenceItem("first", source, mask, 1),
            SdxlRawInferenceItem("second", source.copy(), mask.copy(), 2),
        )
    )

    assert len(outputs) == 2 and len(calls) == 1
    assert calls[0]["prompt"] == ["first", "second"]
    assert calls[0]["height"] == 80 and calls[0]["width"] == 64
    assert len(calls[0]["image"]) == len(calls[0]["mask_image"]) == 2  # type: ignore[arg-type]
