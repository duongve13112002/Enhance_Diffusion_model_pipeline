"""CPU contract tests of the Qwen-Image-2.1 qualification runners and evidence validators.

Every GPU-facing boundary (the transient-child adapter, the managed service, nvidia-smi
and the process-tree RSS probe) is replaced by an explicitly labelled test double. The
adapter double drives the real ``Qwen21ReferenceEditBackend`` with a fake pipeline, so
admission, the ``prompt_too_long`` gate and provenance are the production code paths.
None of this is live inference evidence.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import sys
import threading
import time
import types
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from PIL import Image
from test_qwen21_editor import (
    QwenPipeline,
    _tokenizer_loader,
    fake_torch,
    qwen_config,
    with_references,
)

import image_correction.qwen21_qualification as q
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import EditorResult, MaskTransport
from image_correction.editor_service import EditorBatchObservation
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend
from image_correction.qwen_smoke import MissedSamples
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.config_factories import gguf_package_identity, safetensors_package_identity
from tests.support.qualification import TEST_QUALIFICATION


@pytest.fixture(autouse=True)
def shared_torch_precision_double(monkeypatch: pytest.MonkeyPatch) -> None:
    """All mocked workers in a process share the same Torch backend globals."""
    runtime = fake_torch()
    monkeypatch.setattr(
        __import__(__name__, fromlist=["fake_torch"]), "fake_torch", lambda: runtime
    )


GIB = 1 << 30
QWEN_IDENTITY = gguf_package_identity("qwen_image_2_1")


def _probe(_timeout: float, include_gpus: bool) -> ResourceInventory:
    return ResourceInventory(
        host=HostMemory(32 * GIB, 24 * GIB),
        devices=(DeviceMemory(0, 8 * GIB, 8 * GIB),) if include_gpus else (),
    )


def _gpu(_ids: Sequence[int]) -> list[dict[str, object]]:
    return [
        {
            "index": 0,
            "name": "Test double GPU",
            "memory_total_mib": 8151,
            "memory_used_mib": 0,
            "driver_version": "0.0",
        }
    ]


def _png(color: tuple[int, int, int], size: int | tuple[int, int] = 1024) -> bytes:
    width, height = (size, size) if isinstance(size, int) else size
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _profile_size(resolved: Any) -> tuple[int, int]:
    """The profile's Qwen geometry ceiling, which a base source must reach."""

    local = resolved.settings.editor.local
    return local.source_max_side, local.source_max_pixels // local.source_max_side


class FakeAdapter:
    """Test double of ``EditorProcessAdapter``: one fresh real backend per compute batch."""

    def __init__(self, backend_root: Path) -> None:
        self.root = backend_root
        self.generation = 0
        self.closed = False

    def _backend(self, torch: Any = None) -> Qwen21ReferenceEditBackend:
        # The double admits the largest size the 8 GB profile tries (decision 28);
        # the profile's own ceiling is enforced by _normalize_source.
        config = qwen_config(
            self.root,
            source_min_side=256,
            source_max_side=2048,
            source_max_pixels=4_194_304,
            condition_resolution=1024,
            max_prompt_tokens=2048,
            max_prompt_characters=16384,
        )
        return Qwen21ReferenceEditBackend(
            config,
            pipeline_loader=lambda _config: (
                QwenPipeline(),
                torch if torch is not None else fake_torch(),
            ),
            tokenizer_loader=_tokenizer_loader,
        )

    def snapshot(self) -> SimpleNamespace:
        return SimpleNamespace(
            generation=self.generation,
            compute_child_alive=False,
            compute_child_reaped=True,
            cleanup_verified=True,
            last_startup_seconds=0.5,
            last_inference_seconds=0.0,  # Windows monotonic ticks are coarse.
        )

    def _owned_process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def qwen_position_budget(self, request: Any) -> Any:
        return self._backend().position_budget(request)

    def edit_batch(self, items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
        from tests.support.precision import configured_cudnn

        torch = fake_torch()
        torch.get_float32_matmul_precision = lambda: "highest"
        # Labelled virtual compute-child ownership; parent startup remains real.
        with configured_cudnn(torch, False):
            backend = self._backend(torch)
            for item in items:
                backend.compatibility_key(item.request)
            self.generation += 1
            return backend.edit_batch(items)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def run_dir(project_root: Path) -> Iterator[str]:
    relative = f"runs/test-qwen21-{uuid.uuid4().hex[:12]}"
    yield relative
    shutil.rmtree(project_root / relative, ignore_errors=True)


def _dev_payload(project_root: Path, *, references: bool = False) -> dict[str, Any]:
    """The dev profile, by default with the ``qwen-image`` references disabled.

    R2 P4a enabled three references on the dev listener; the instruction-only tests
    keep exercising the unchanged no-reference path.
    """

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    if not references:
        payload["editor"]["local_services"]["qwen-image"].update(
            reference_evaluation_enabled=False,
            reference_hard_limit=0,
            reference_soft_limit=0,
            max_total_reference_pixels=1,
        )
        payload["editor"]["services"]["qwen-image"]["reference_evaluation_enabled"] = False
        routes = payload["editor"]["openai_images_routes"]
        routes["qwen-image-images-edit"]["max_reference_images"] = 0
    return payload


def _dev_settings(project_root: Path, *, references: bool = False) -> Any:
    payload = _dev_payload(project_root, references=references)
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


@pytest.fixture
def qwen_resolved(project_root: Path) -> Any:
    loaded = _dev_settings(project_root)
    return q._route_resolved(loaded, loaded.settings.editor.local_services["qwen-image"])


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch, project_tmp: Path) -> list[FakeAdapter]:
    adapters: list[FakeAdapter] = []

    def adapter(_config: object) -> FakeAdapter:
        created = FakeAdapter(project_tmp)
        adapters.append(created)
        return created

    def backend_config(_root: Path, _paths: object, local: Any, _envelope: object) -> Any:
        assert local.qwen_image is not None
        return SimpleNamespace(
            source_min_side=local.source_min_side,
            source_max_side=local.source_max_side,
            source_max_pixels=local.source_max_pixels,
            source_size_multiple=local.source_size_multiple,
            condition_resolution=local.qwen_image.condition_resolution,
            condition_size_policy=local.qwen_image.condition_size_policy,
            inference_steps=local.inference_steps,
            use_kv_cache=local.qwen_image.use_kv_cache,
        )

    monkeypatch.setattr(q, "EditorProcessAdapter", adapter)
    monkeypatch.setattr(q, "_backend_config", backend_config)
    monkeypatch.setattr(
        q,
        "_process_config",
        lambda *_args: SimpleNamespace(
            startup_timeout_seconds=1.0,
            request_timeout_seconds=1.0,
            shutdown_seconds=0.1,
            kill_seconds=0.1,
        ),
    )
    monkeypatch.setattr(q, "_base_config_sha256", lambda *_args: "c" * 64)
    monkeypatch.setattr(q, "_prove_closure", lambda _backend: _closure())
    monkeypatch.setattr(q, "_service_config_sha256", lambda _resolved: "e" * 64)
    monkeypatch.setattr(q, "_gpu_memory_snapshot", _gpu)
    monkeypatch.setattr(q, "_process_tree_rss_bytes", lambda _ids: 1_000_000)
    # The parent counts HTTP budgets with the real backend and the test tokenizer.
    monkeypatch.setattr(
        q,
        "_position_budgets",
        lambda _backend, requests: {
            request.request_id: q.Qwen21PositionBudgetEvidence.from_budget(
                FakeAdapter(project_tmp).qwen_position_budget(request),
                1 + len(request.references),
            )
            for request in requests
        },
    )
    return adapters


def _closure(**transformer: Any) -> q.Qwen21ClosureReport:
    """Synthetic closure numbers equal to the pinned package (test double of the proof)."""

    return q.Qwen21ClosureReport.model_validate(
        {
            "transformer": {
                "expected_parameters": 297,
                "raw_tensors": 297,
                "split_tensors": 0,
                "type_counts": {"Q4_K": 165, "Q6_K": 64, "BF16": 68},
                "keymap": "QwenImage21KeyMap",
                **transformer,
            },
            "text_encoder": {
                "expected_parameters": 750,
                "loaded_parameters": 748,
                "unused_parameters": ["lm_head.weight", "model.language_model.norm.weight"],
                "quantized_weights": 254,
                "marker_formats": ["int8_tensorwise"],
                "convrot_group_sizes": [256],
            },
            "vae": {"expected_parameters": 238, "file_tensors": 238},
        }
    )


def test_closure_report_accepts_only_the_pinned_package() -> None:
    assert _closure().transformer.raw_tensors == 297
    with pytest.raises(ValueError, match="closure differs"):
        _closure(raw_tensors=296)
    with pytest.raises(ValueError, match="closure differs"):
        _closure(keymap="OtherKeyMap")


def test_closure_failure_is_a_qualification_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction.qwen21_artifacts import Qwen21PackageError

    def failing(*_args: object) -> object:
        raise Qwen21PackageError("tensor_contract_mismatch", "missing tensor")

    monkeypatch.setattr(q, "prove_qwen21_closure", failing)
    backend = SimpleNamespace(
        official_snapshot_path=Path("a"),
        transformer_gguf_path=Path("b"),
        text_encoder_path=Path("c"),
        vae_path=Path("d"),
    )
    with pytest.raises(q.Qwen21QualificationError, match="closure"):
        q._prove_closure(backend)  # type: ignore[arg-type]


def _qualification_service(project_tmp: Path, expected_identity: object) -> Any:
    """Stand in for the service factory; R2 P4a R1 requires the base package identity."""

    def factory(
        _resolved: object,
        *,
        base_capabilities: object,
        batch_observer: Any,
        package_identity: object,
        resource_inventory_probe: object,
    ) -> FakeService:
        assert package_identity == expected_identity
        return FakeService(project_tmp, batch_observer)

    return factory


class FakeService:
    """Test double of the qualification service: two callers meet in one batch."""

    def __init__(self, backend_root: Path, observer: Any) -> None:
        self.adapter = FakeAdapter(backend_root)
        self.observer = observer
        self.barrier = threading.Barrier(2)
        self.lock = threading.Lock()
        self.arrivals: list[str] = []
        self.closed = False
        self.model_resident = False
        self._registries: dict[int, object] = {}

    def snapshot(self) -> Any:
        from image_correction.concurrency import ConcurrencySnapshot

        if not self.arrivals:
            return ConcurrencySnapshot(0, 0, 0, 0, 0, 0, 0, 0)
        return ConcurrencySnapshot(2, 2, 0, 0, 0, 0, 1, 2)

    def edit(self, request: Any) -> EditorResult:
        with self.lock:
            self.arrivals.append(request.request_id)
        self.barrier.wait(timeout=5.0)
        with self.lock:
            if len(self.arrivals) == 2:
                self.arrivals.append("observed")
                self.observer(
                    EditorBatchObservation(
                        slot=0,
                        request_ids=tuple(sorted(q.SERVICE_IDS)),
                        started_monotonic=1.0,
                        ended_monotonic=3.0,
                        outcome="completed",
                    )
                )
        # Virtual compute children share the fixture's process-wide ownership registry.
        with self.lock:
            result = self.adapter.edit_batch((EditorWorkItem(request),))[0]
        time.sleep(0.01)
        return result

    def close(self, *, timeout_seconds: float | None = None) -> None:
        del timeout_seconds
        self.closed = True

    def lifecycle_snapshot(self) -> dict[str, object]:
        return {
            "healthy": True,
            "cleanup_verified": True,
            "workers": [
                {
                    "slot": 0,
                    "generation": 1,
                    "generations_reaped": 1,
                    "compute_child_alive": False,
                    "compute_child_reaped": True,
                    "cleanup_verified": True,
                    "healthy": True,
                    "io_worker_alive": False,
                    "last_startup_seconds": 0.5,
                    "last_inference_seconds": 0.25,
                }
            ],
        }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("rejected", "silent_after_run"), [(0, False), (1, False), (1, True)])
def test_base_service_and_route_binding_contract(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    rejected: int,
    silent_after_run: bool,
) -> None:
    source = project_root / run_dir / "input" / "source.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(_png((40, 80, 120), size=_profile_size(qwen_resolved)))

    base = q.run_qwen21_live_qualification(
        qwen_resolved,
        f"{run_dir}/input/source.png",
        f"{run_dir}/base",
        prompt="Paint the mug cobalt blue.",
        seed=7,
        resource_inventory_probe=_probe,
    )

    assert base.rejection.code == "prompt_too_long"
    assert base.rejection.child_spawned is False
    assert [case.name for case in base.cases] == ["instruction"]
    assert base.cases[0].mean_absolute_error > TEST_QUALIFICATION.edit_region_min_mae
    assert base.cases[0].peak_process_tree_rss_bytes == 1_000_000
    assert (base.source_width, base.source_height) == _profile_size(qwen_resolved)
    assert base.use_kv_cache is False and base.condition_resolution == 1024
    assert fakes[0].closed and fakes[0].generation == 1
    base_path = project_root / run_dir / "base" / q.BASE_REPORT
    assert q.validate_qwen21_qualification_report(qwen_resolved, base_path) == base

    monkeypatch.setattr(
        q,
        "editor_service_for_concurrency_qualification_from_settings",
        _qualification_service(project_tmp, base.package_identity),
    )
    if rejected:
        from dataclasses import replace

        original = FakeService.snapshot

        def snapshot(self: FakeService) -> Any:
            if self.arrivals and silent_after_run:
                monkeypatch.setattr(q, "_gpu_memory_snapshot", lambda _ids: [])
                raise RuntimeError("the run's own failure")
            return replace(original(self), rejected=rejected if self.arrivals else 0)

        monkeypatch.setattr(FakeService, "snapshot", snapshot)

    def run_service():
        return q.run_qwen21_service_concurrency_qualification(
            qwen_resolved,
            base_path,
            f"{run_dir}/service",
            prompts=("Paint the mug cobalt blue.", "Paint the mug bright red."),
            seeds=(7, 8),
            resource_inventory_probe=_probe,
        )

    if rejected:
        with pytest.raises(q.Qwen21QualificationError):
            run_service()
        failure = json.loads((project_root / run_dir / "service" / q.SERVICE_FAILURE).read_bytes())
        # A sampler that is silent after the run never replaces the run's own failure.
        if silent_after_run:
            assert failure["error_type"] == "RuntimeError"
            assert failure["failed_check"] != "resource_sampling"
        else:
            assert failure["failed_check"] == "rejected"
        assert failure["resource_returned"] is not silent_after_run
        assert not (project_root / run_dir / "service" / q.SERVICE_REPORT).exists()
        return
    service = run_service()
    assert service.batch_seconds == 2.0 and service.seconds_per_image == 1.0
    assert service.scheduler_max_batch_size == 2
    service_path = project_root / run_dir / "service" / q.SERVICE_REPORT
    assert q.validate_qwen21_service_report(qwen_resolved, base_path, service_path) == service

    payload = _dev_payload(project_root)
    managed = payload["editor"]["local_services"]["qwen-image"]["service"]
    managed["capability_evidence_path"] = f"./{run_dir}/base/{q.BASE_REPORT}"
    managed["capability_evidence_sha256"] = _sha(base_path)
    managed["concurrency_evidence_path"] = f"./{run_dir}/service/{q.SERVICE_REPORT}"
    managed["concurrency_evidence_sha256"] = _sha(service_path)
    bound = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    binding = q.load_qwen21_route_binding(bound, "qwen-image")
    capabilities = binding.capabilities
    assert capabilities.capability_id.startswith("qwen21-instruction-")
    assert capabilities.mask_transport is MaskTransport.NONE
    assert capabilities.max_concurrent_requests == 2
    assert capabilities.concurrency_evidence is not None
    assert capabilities.supports_pixel_exact is False
    assert binding.source_sha256 == base.source_sha256

    # Production routing additionally requires the HTTP report, which is absent here.
    from image_correction.correction_production import (
        CorrectionProductionError,
        _load_route_capabilities,
    )

    with pytest.raises(CorrectionProductionError, match="Qwen-Image route evidence"):
        _load_route_capabilities(bound, "qwen-image")

    http_path = _write_http_report(bound, binding, project_root / run_dir / "http", project_tmp)
    route = payload["editor"]["services"]["qwen-image"]
    route["http_evidence_path"] = f"./{run_dir}/http/{q.HTTP_REPORT}"
    route["http_evidence_sha256"] = _sha(http_path)
    served = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    served_binding = q.load_qwen21_route_binding(served, "qwen-image")
    assert served_binding.capabilities == capabilities
    assert q.validate_qwen21_http_report(served, served_binding).route_id == "qwen-image"
    assert _load_route_capabilities(served, "qwen-image") == capabilities
    # R2 P4a (D3): GGUF evidence never qualifies a configured safetensors package, and
    # evidence of another GGUF package never qualifies this one, at every loader.
    for other, message in (
        (
            safetensors_package_identity("qwen_image_2_1"),
            "gguf evidence cannot qualify a safetensors package",
        ),
        (
            QWEN_IDENTITY.model_copy(update={"transformer_digest": "f" * 64}),
            "names another package than the profile",
        ),
    ):
        with monkeypatch.context() as scoped:
            scoped.setattr(q, "configured_package_identity", lambda *_args, o=other: o)
            with pytest.raises(q.Qwen21QualificationError, match=message):
                q.validate_qwen21_qualification_report(qwen_resolved, base_path)
            with pytest.raises(q.Qwen21QualificationError, match=message):
                q.validate_qwen21_service_report(qwen_resolved, base_path, service_path)
            with pytest.raises(q.Qwen21QualificationError, match=message):
                q.load_qwen21_route_binding(served, "qwen-image")
            with pytest.raises(q.Qwen21QualificationError) as raised:
                q.validate_qwen21_http_report(served, served_binding)
            assert message in str(raised.value.__cause__)

    doubles = _install_managed_qwen_doubles(project_root, monkeypatch)
    verified_bundles, backend_budgets, admission_loads = (
        doubles.verified_bundles,
        doubles.backend_budgets,
        doubles.admission_loads,
    )
    fixture_models = doubles.fixture_models
    managed_service = None
    try:
        managed_service = q.qwen21_service_from_settings(
            q._route_resolved(served, served.settings.editor.local_services["qwen-image"]),
            "qwen-image",
            resource_inventory_probe=_probe,
        )
        assert managed_service.capabilities == capabilities
        assert not managed_service.model_resident
        assert len(verified_bundles) == 1
        # Admission state is ready before the first request, without a model load.
        assert len(admission_loads) == 1
        # B3: the child reads the declared byte budgets itself; only the GPU slot is passed.
        assert backend_budgets == [{"gpu_id": 0}]
    finally:
        if managed_service is not None:
            managed_service.close(timeout_seconds=5.0)
        shutil.rmtree(fixture_models, ignore_errors=True)

    provenance = http_path.parent / "provenance-qwen-http-a.json"
    provenance.write_bytes(provenance.read_bytes() + b" ")
    with pytest.raises(q.Qwen21QualificationError, match="HTTP evidence is invalid"):
        q.validate_qwen21_http_report(served, served_binding)

    # Any change to a bound file makes the evidence stale.
    candidate = base_path.parent / base.cases[0].output_file
    candidate.write_bytes(candidate.read_bytes() + b"x")
    with pytest.raises(q.Qwen21QualificationError, match="changed"):
        q.validate_qwen21_qualification_report(qwen_resolved, base_path)


def _install_managed_qwen_doubles(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> SimpleNamespace:
    """Install the labelled doubles a managed Qwen listener needs to build on the CPU.

    The real 15 GB component bundle is never hashed, the backend config is a tiny fixture
    under ``models/editors`` and the pinned admission tokenizer is the tiny test tokenizer.
    The caller removes ``fixture_models``.
    """

    import image_correction.editor_service as editor_service_module
    import image_correction.qwen21_editor as qwen_editor_module

    doubles = SimpleNamespace(
        verified_bundles=[],
        backend_budgets=[],
        admission_loads=[],
        fixture_models=project_root / "models" / "editors" / f"test-q21-{uuid.uuid4().hex[:12]}",
    )
    monkeypatch.setattr(
        editor_service_module,
        "qwen21_bundle_from_settings",
        lambda _paths, local: doubles.verified_bundles.append(local) or SimpleNamespace(),
    )

    def backend_config(_root: Path, _bundle: object, local: Any, **budgets: Any) -> Any:
        doubles.backend_budgets.append(budgets)
        # The process config requires the backend under the same project root and
        # with the route's own output bound.
        return qwen_config(
            project_root, name=doubles.fixture_models.name, max_output_bytes=local.max_output_bytes
        )

    monkeypatch.setattr(
        editor_service_module, "qwen21_backend_config_from_settings", backend_config
    )

    # Test double of the pinned tokenizer: service construction loads admission state.
    def admission_tokenizer(config: Any) -> tuple[Any, int]:
        doubles.admission_loads.append(config)
        return _tokenizer_loader(config)

    monkeypatch.setattr(qwen_editor_module, "_load_pinned_tokenizer", admission_tokenizer)
    return doubles


@contextlib.contextmanager
def _functions_started_in(modules: Sequence[Any]) -> Iterator[list[str]]:
    """Record every Python function that starts in ``modules``, on any thread (PEP 669)."""

    monitoring = sys.monitoring
    tool = next((tool for tool in range(6) if monitoring.get_tool(tool) is None), None)
    assert tool is not None, "no free sys.monitoring tool ID"
    files = {module.__file__ for module in modules}
    started: list[str] = []
    lock = threading.Lock()

    def on_start(code: types.CodeType, _offset: int) -> None:
        if code.co_filename in files:
            with lock:
                started.append(f"{Path(code.co_filename).name}:{code.co_qualname}")

    monitoring.use_tool_id(tool, "wp12b2d-severity")
    try:
        monitoring.register_callback(tool, monitoring.events.PY_START, on_start)
        monitoring.set_events(tool, monitoring.events.PY_START)
        yield started
    finally:
        monitoring.set_events(tool, monitoring.events.NO_EVENTS)
        monitoring.register_callback(tool, monitoring.events.PY_START, None)
        monitoring.free_tool_id(tool)


def test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_two(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP12-B2d severity, part 2: no function of the four modules runs on the Qwen path.

    Traced on every thread: the base and service qualifications, the managed listener the
    HTTP serve child builds (``serve_editor_service`` with ``http_qualification_child``),
    the HTTP driver and its validator, and the production route composition that consumes
    the HTTP report. Part 1 (``test_evidence_hash_scopes.py``) shows which of those entries
    cannot import without each module. Together: an edit to one of them could only break an
    import loudly, not change what the exercised Qwen path computes. A positive control
    proves the trace sees calls into these files.
    """

    from image_correction import editor_service as editor_service_module
    from image_correction import (
        external_openai_services,
        flux_prompt_tokens,
        flux_reference_prompt,
        reference_downscale,
    )
    from image_correction import managed_service_server as server_module
    from image_correction.correction_production import _load_route_capabilities

    watched = (
        external_openai_services,
        flux_prompt_tokens,
        flux_reference_prompt,
        reference_downscale,
    )
    doubles = _install_managed_qwen_doubles(project_root, monkeypatch)
    # Test double: the child composition must not query a physical NVIDIA inventory.
    monkeypatch.setattr(editor_service_module, "discover_resource_inventory", _probe)
    monkeypatch.setattr(
        server_module, "managed_runtime_environment", lambda *_args: contextlib.nullcontext()
    )
    apps: list[object] = []
    try:
        with _functions_started_in(watched) as started:
            payload, bound, _base, _service = _bound_qwen_route(
                project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
            )
            # The serve child's own composition, without a network listener.
            server_module.serve_editor_service(
                bound,
                service_id="qwen-image-editor",
                run_server=lambda app, **_options: apps.append(app),
                http_qualification_child=True,
            )
            binding = q.load_qwen21_route_binding(bound, "qwen-image")
            _fake_http_boundary(monkeypatch, project_tmp, bound, binding, _FakeServedProcess())
            q.run_qwen21_http_qualification(
                bound,
                config_path=Path("configs/dev.yaml"),
                route_id="qwen-image",
                prompt="Paint the mug cobalt blue.",
                reference_prompt=None,
                seed_a=1,
                seed_b=2,
            )
            http_path = project_root / run_dir / "http" / q.HTTP_REPORT
            route = payload["editor"]["services"]["qwen-image"]
            route["http_evidence_path"] = f"./{run_dir}/http/{q.HTTP_REPORT}"
            route["http_evidence_sha256"] = _sha(http_path)
            served = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
            served_binding = q.load_qwen21_route_binding(served, "qwen-image")
            q.validate_qwen21_http_report(served, served_binding)
            assert _load_route_capabilities(served, "qwen-image") == served_binding.capabilities
            observed = list(started)
            # Positive control: a call into a watched file is recorded.
            reference_downscale.planned_reference_size(2, 2, 4, 1, 0.02)
    finally:
        shutil.rmtree(doubles.fixture_models, ignore_errors=True)
    assert len(apps) == 1 and len(doubles.verified_bundles) == 1
    assert observed == []
    assert started[0] == "reference_downscale.py:planned_reference_size"


def _write_http_report(
    resolved: Any, binding: q.Qwen21RouteBinding, output: Path, backend_root: Path
) -> Path:
    """Write a synthetic, internally consistent HTTP report (test double of a live run)."""

    from image_correction.editor_concurrency_smoke import (
        ServiceBatchEvidence,
        ServiceCallerEvidence,
    )
    from image_correction.flux2_smoke import GpuSample

    output.mkdir(parents=True)
    local = resolved.settings.editor.local_for_route(binding.route_id)
    route = resolved.settings.editor.services[binding.route_id]
    candidates = []
    for index, request_id in enumerate(sorted(q.HTTP_CALLER_IDS)):
        source = _png((40, 80, 120), size=(binding.source_width, binding.source_height))
        assert hashlib.sha256(source).hexdigest() == binding.source_sha256
        request = q.qwen21_request(
            request_id,
            source,
            ImageSize(width=binding.source_width, height=binding.source_height),
            binding.capabilities,
            prompt="Paint the mug cobalt blue.",
            seed=index,
        )
        adapter = FakeAdapter(backend_root)
        budget = adapter.qwen_position_budget(request)
        result = adapter.edit_batch((EditorWorkItem(request),))[0]
        assert result.candidate is not None and result.provenance is not None
        image = result.candidate.data
        provenance = result.provenance.model_dump_json().encode()
        (output / f"candidate-{request_id}.png").write_bytes(image)
        (output / f"provenance-{request_id}.json").write_bytes(provenance)
        candidates.append(
            q.Qwen21HttpCandidate(
                request_id=request_id,
                source_sha256=binding.source_sha256,
                reference_sha256s=(),
                seed=index,
                position_budget=q.Qwen21PositionBudgetEvidence.from_budget(budget, 1),
                output_file=f"candidate-{request_id}.png",
                provenance_file=f"provenance-{request_id}.json",
                image_sha256=hashlib.sha256(image).hexdigest(),
                provenance_sha256=hashlib.sha256(provenance).hexdigest(),
                byte_count=len(image),
                width=binding.source_width,
                height=binding.source_height,
                submitted_monotonic=1.0 + index,
                completed_monotonic=5.0 + index,
                raw_candidate_retained=True,
            )
        )
    capacity, transport = q._wire_config_digests(resolved, binding, local)
    gpu = GpuSample.model_validate(_gpu((0,))[0])
    report = q.Qwen21HttpReport(
        schema_version="0.1",
        evidence_type="http_gpu_live",
        test="qwen21_two_http_callers",
        passed=True,
        production_eligible=route.production_eligible,
        evaluation_only=route.evaluation_only,
        pixel_exact_supported=False,
        mask_transport="none",
        cloud_called=False,
        credential_loaded=False,
        route_id=binding.route_id,
        protocol="project_editor_v1",
        managed_service_id=binding.managed_service_id,
        server_pid=4242,
        base_url=binding.base_url,
        package_id=route.model_id,
        capability_id=binding.capabilities.capability_id,
        backend_id="qwen_image_2_1",
        provider_id="weellm_diffusers",
        model_id="qwen-image-2.1-q4-k-m-qwen3vl-8b-int8-convrot-vae-f32",
        model_revision="b3179ad355be050328e483a9dfdd9e60cd62adfa",
        runtime_revision=binding.capabilities.runtime_revision,
        package_identity=QWEN_IDENTITY,
        base_report_sha256=binding.base_report_sha256,
        service_report_sha256=binding.service_report_sha256,
        implementation_sha256=q._files_sha256(q.HTTP_IMPLEMENTATION_FILES),
        configuration_sha256=q.http_configuration_sha256(resolved, binding),
        service_capacity_sha256=capacity,
        transport_config_sha256=transport,
        prompt_sha256="a" * 64,
        gpu_ids=(0,),
        max_concurrent_requests=2,
        max_batch_size=2,
        callers=tuple(
            ServiceCallerEvidence(
                request_id=item.request_id,
                submitted_monotonic=item.submitted_monotonic,
                completed_monotonic=item.completed_monotonic,
                outcome="completed",
            )
            for item in candidates
        ),
        observed_batch=ServiceBatchEvidence(
            slot=0,
            request_ids=tuple(sorted(q.HTTP_CALLER_IDS)),
            started_monotonic=2.0,
            ended_monotonic=4.0,
            outcome="completed",
        ),
        candidates=tuple(candidates),
        reference_case=None,
        exercised_reference_count=0,
        scheduler_admitted=2,
        scheduler_completed=2,
        scheduler_rejected=0,
        scheduler_max_batch_size=2,
        wrong_capability_rejected=True,
        wrong_capability_admission_unchanged=True,
        model_resident_after=False,
        lifecycle_cleanup_verified=True,
        scheduler_worker_count_after=0,
        baseline_gpu=gpu,
        peak_gpu_used_mib=4620,
        after_gpu=gpu,
        process_tree_peak_rss_bytes=1,
        process_reaped=True,
        process_tree_reaped=True,
        resource_returned=True,
        teardown_complete=True,
        qualification=TEST_QUALIFICATION,
    )
    path = output / q.HTTP_REPORT
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return path


def test_base_runner_rejects_invalid_inputs_before_any_child(
    project_root: Path, run_dir: str, qwen_resolved: Any, fakes: list[FakeAdapter]
) -> None:
    source = project_root / run_dir / "input" / "source.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(_png((40, 80, 120), size=512))

    def run(**overrides: Any) -> None:
        arguments: dict[str, Any] = {
            "prompt": "Paint the mug blue.",
            "seed": 7,
            "resource_inventory_probe": _probe,
        }
        arguments.update(overrides)
        q.run_qwen21_live_qualification(
            qwen_resolved,
            arguments.pop("source", f"{run_dir}/input/source.png"),
            arguments.pop("output", f"{run_dir}/base"),
            **arguments,
        )

    with pytest.raises(q.Qwen21QualificationError, match="seed"):
        run(seed=-1)
    with pytest.raises(q.Qwen21QualificationError, match="prompt"):
        run(prompt="   ")
    with pytest.raises(q.Qwen21QualificationError, match="reference hard limit"):
        run(reference_images=(f"{run_dir}/input/source.png",), reference_prompt="x")
    with pytest.raises(q.Qwen21QualificationError, match="under runs"):
        run(output="configs/qwen-output")
    with pytest.raises(q.Qwen21QualificationError, match="geometry ceiling"):
        run()
    assert fakes == []  # The adapter is created only after the source geometry passes.


def test_prompt_rejection_proof_requires_a_pre_compute_token_rejection(
    project_tmp: Path, qwen_resolved: Any
) -> None:
    local = qwen_resolved.settings.editor.local
    capabilities = q._base_capabilities(
        QWEN_IDENTITY, "c" * 64, 0, False, reference_manifest_required=True
    )
    source = _png((40, 80, 120))
    size = ImageSize(width=1024, height=1024)
    adapter = FakeAdapter(project_tmp)
    evidence = q._prove_prompt_rejection(adapter, source, size, capabilities, local)
    assert evidence.rejected_by_token_budget is True
    assert evidence.compiled_prompt_characters <= local.max_prompt_characters

    class Accepting(FakeAdapter):
        def edit_batch(self, items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
            return ()

    with pytest.raises(q.Qwen21QualificationError, match="not rejected"):
        q._prove_prompt_rejection(Accepting(project_tmp), source, size, capabilities, local)

    class OtherCode(FakeAdapter):
        def edit_batch(self, items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
            raise LocalEditorError("unsupported", "different")

    with pytest.raises(q.Qwen21QualificationError, match="differently"):
        q._prove_prompt_rejection(OtherCode(project_tmp), source, size, capabilities, local)


def test_resource_sampler_ends_on_its_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "_gpu_memory_snapshot", _gpu)
    monkeypatch.setattr(q, "_process_tree_rss_bytes", lambda ids: 10 * len(ids))
    sampler = q._ResourceSampler(0, lambda: (1, 2), deadline_seconds=0.5)
    started = time.monotonic()
    sampler.start()
    sampler._thread.join(timeout=10)
    assert not sampler._thread.is_alive()
    assert time.monotonic() - started < 10
    sampler.sample_now()
    sampler.stop()
    assert sampler.peaks() == (0, 20)
    assert sampler.window(0.0, 0.0) == (0, 0)

    def failing() -> tuple[int, ...]:
        raise RuntimeError("process table unavailable")

    broken = q._ResourceSampler(0, failing, deadline_seconds=0.1)
    broken.sample_now()
    assert broken.peaks() == (0, 0)


def test_request_builder_and_capabilities_are_maskless() -> None:
    capabilities = q._base_capabilities(
        QWEN_IDENTITY, "a" * 64, 2, True, reference_manifest_required=True
    )
    assert capabilities.max_reference_images == 2
    assert capabilities.reference_support.value == "multiple"
    assert (
        q._base_capabilities(
            QWEN_IDENTITY, "a" * 64, 2, False, reference_manifest_required=True
        ).max_reference_images
        == 0
    )
    reference = _png((0, 0, 200), size=64)
    request = q.qwen21_request(
        "qwen-ref",
        _png((1, 2, 3), size=64),
        ImageSize(width=64, height=64),
        capabilities,
        prompt="Use the reference color.",
        seed=3,
        references=(reference, reference),
    )
    assert request.schema_version == "0.2"
    assert request.selected_mask_transport is MaskTransport.NONE
    assert request.native_mask is None
    assert [item.reference_id for item in request.references] == [
        "reference-0-qwen-ref",
        "reference-1-qwen-ref",
    ]
    plain = q.qwen21_request(
        "qwen-plain",
        _png((1, 2, 3), size=64),
        ImageSize(width=64, height=64),
        q._base_capabilities(QWEN_IDENTITY, "a" * 64, 0, False, reference_manifest_required=True),
        prompt="Paint it.",
        seed=0,
        requirement_texts=("First.", "Second."),
    )
    assert plain.schema_version == "0.1"
    assert [item.text for item in plain.requirements] == ["First.", "Second."]


def _budget(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "condition_count": 1,
        "prompt_tokens": 12,
        "text_tokens": 46,
        "condition_frames": 64,
        "target_frame": 110,
        "rope_limit": 8192,
    }
    values.update(updates)
    return values


def _case(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name": "instruction",
        "request_id": "qwen-base-instruction",
        "source_sha256": "a" * 64,
        "reference_sha256s": (),
        "seed": 1,
        "prompt_tokens_checked": True,
        "position_budget": _budget(),
        "output_file": "candidate-instruction.png",
        "output_sha256": "b" * 64,
        "provenance_file": "provenance-instruction.json",
        "provenance_sha256": "c" * 64,
        "width": 1024,
        "height": 1024,
        "startup_seconds": 1.0,
        "inference_seconds": 2.0,
        "wall_seconds": 3.0,
        "peak_gpu_used_mib": 4000,
        "peak_process_tree_rss_bytes": 1,
        "mean_absolute_error": 12.0,
        "child_reaped": True,
        "raw_candidate_retained": True,
        "client_postprocessing": "none",
    }
    values.update(updates)
    return values


@pytest.mark.parametrize(
    "updates",
    (
        {"request_id": "qwen-base-reference"},
        {"reference_sha256s": ("d" * 64,)},
        {"inference_seconds": 5.0},
        # R2 P4a: the recorded budget must count every condition image.
        {"position_budget": _budget(condition_count=2)},
    ),
)
def test_case_evidence_rejects_inconsistent_claims(updates: dict[str, Any]) -> None:
    q.Qwen21CaseEvidence.model_validate(_case())
    with pytest.raises(ValueError):
        q.Qwen21CaseEvidence.model_validate(_case(**updates))


@pytest.mark.parametrize(
    ("updates", "accepted"),
    (
        ({}, True),
        # The target frame is the first position after the text and every condition.
        ({"target_frame": 111}, False),
        ({"target_frame": 109}, False),
        ({"condition_frames": 8145, "target_frame": 8191}, True),
        ({"condition_frames": 8146, "target_frame": 8192}, False),
        ({"condition_count": 2, "condition_frames": 1, "target_frame": 47}, False),
        ({"prompt_tokens": 46}, False),
        ({"rope_limit": 4096}, False),
    ),
)
def test_position_budget_evidence_requires_the_sum_and_rope_limit(
    updates: dict[str, Any], accepted: bool
) -> None:
    """R2 P4a T2: ``target_frame == text_tokens + condition_frames`` below the RoPE table."""

    if accepted:
        q.Qwen21PositionBudgetEvidence.model_validate(_budget(**updates))
        return
    with pytest.raises(ValueError, match="position budget evidence is inconsistent"):
        q.Qwen21PositionBudgetEvidence.model_validate(_budget(**updates))


def test_position_budgets_counts_with_the_real_admission_backend(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a T3: the real ``_position_budgets`` body, with only the tokenizer doubled."""

    import image_correction.qwen21_editor as qwen_editor_module
    from image_correction.qwen21_editor import condition_frames

    loads: list[object] = []

    def tokenizer(config: Any) -> tuple[Any, int]:
        loads.append(config)
        return _tokenizer_loader(config)

    monkeypatch.setattr(qwen_editor_module, "_load_pinned_tokenizer", tokenizer)
    config = replace(
        qwen_config(project_tmp),
        reference_evaluation_enabled=True,
        reference_hard_limit=2,
        reference_soft_limit=2,
        max_total_reference_pixels=2 * 64 * 32,
    )
    capabilities = q._base_capabilities(
        QWEN_IDENTITY, "a" * 64, 2, True, reference_manifest_required=True
    )
    source = _png((1, 2, 3), size=64)
    plain = q.qwen21_request(
        "qwen-plain",
        source,
        ImageSize(width=64, height=64),
        capabilities,
        prompt="Paint the mug cobalt blue.",
        seed=1,
    )
    reference = q.qwen21_request(
        "qwen-reference",
        source,
        ImageSize(width=64, height=64),
        capabilities,
        prompt="Paint the mug like the references.",
        seed=2,
        references=(_png((9, 9, 9), size=(64, 32)), _png((8, 8, 8), size=(32, 64))),
    )
    budgets = q._position_budgets(config, (plain, reference))
    assert loads, "the pinned tokenizer loader was not used"
    assert set(budgets) == {"qwen-plain", "qwen-reference"}
    assert budgets["qwen-plain"].condition_count == 1
    assert budgets["qwen-reference"].condition_count == 3
    resolution = config.condition_resolution
    assert budgets["qwen-plain"].condition_frames == condition_frames(resolution, [(64, 64)])
    assert budgets["qwen-reference"].condition_frames == condition_frames(
        resolution, [(64, 64), (64, 32), (32, 64)]
    )
    assert budgets["qwen-reference"].condition_frames > budgets["qwen-plain"].condition_frames
    for budget in budgets.values():
        assert budget.target_frame == budget.text_tokens + budget.condition_frames
    # A backend that refuses references refuses the whole budget before any launch.
    with pytest.raises(q.Qwen21QualificationError, match="position budget is refused"):
        q._position_budgets(qwen_config(project_tmp), (plain, reference))


def test_rejection_evidence_must_exercise_the_token_budget() -> None:
    values = {
        "request_id": "qwen-base-prompt-too-long",
        "code": "prompt_too_long",
        "compiled_prompt_characters": 9000,
        "max_prompt_characters": 16384,
        "max_prompt_tokens": 2048,
        "rejected_by_token_budget": True,
        "child_spawned": False,
    }
    q.Qwen21RejectionEvidence.model_validate(values)
    with pytest.raises(ValueError, match="token budget"):
        q.Qwen21RejectionEvidence.model_validate({**values, "compiled_prompt_characters": 20000})
    with pytest.raises(ValueError):
        q.Qwen21RejectionEvidence.model_validate({**values, "child_spawned": True})


def test_report_readers_reject_non_finite_and_oversized_json(
    project_root: Path, run_dir: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = project_root / run_dir
    directory.mkdir(parents=True)
    report = directory / "report.json"
    report.write_text('{"x": NaN}', encoding="utf-8")
    with pytest.raises(q.Qwen21QualificationError, match="invalid"):
        q._read_model(report, q.Qwen21RejectionEvidence)
    monkeypatch.setattr(q, "_MAX_REPORT_BYTES", 4)
    with pytest.raises(q.Qwen21QualificationError, match="byte bound"):
        q._read_model(report, q.Qwen21RejectionEvidence)
    with pytest.raises(q.Qwen21QualificationError, match="under runs"):
        q._run_file(project_root, "configs/dev.yaml")


def test_failure_record_is_redacted_and_written_once(project_tmp: Path) -> None:
    path = project_tmp / "failure.json"
    q._write_failure(path, RuntimeError("secret detail"), False, True)
    q._write_failure(path, q.Qwen21QualificationError("second"), True, True)
    recorded = json.loads(path.read_text(encoding="utf-8"))
    assert recorded["error_type"] == "RuntimeError"
    assert recorded["error_reason"] is None
    assert recorded["passed"] is False and recorded["cleanup_verified"] is False


class ReferenceAdapter(FakeAdapter):
    """Test double whose real backend admits exactly one ordered reference."""

    def _backend(self, torch: Any = None) -> Qwen21ReferenceEditBackend:
        base = super()._backend(torch)
        config = replace(with_references(base.config), max_total_reference_pixels=1_048_576)
        return Qwen21ReferenceEditBackend(
            config,
            pipeline_loader=lambda _config: (
                QwenPipeline(),
                torch if torch is not None else fake_torch(),
            ),
            tokenizer_loader=_tokenizer_loader,
        )


def test_base_runner_exercises_the_profile_reference_limit(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded = load_runtime_settings("configs/qwen-image-2-1.example.yaml", project_root)
    resolved = q._route_resolved(loaded, loaded.settings.editor.local_services["qwen-image"])
    monkeypatch.setattr(q, "EditorProcessAdapter", lambda _config: ReferenceAdapter(project_tmp))
    inputs = project_root / run_dir / "input"
    inputs.mkdir(parents=True)
    (inputs / "source.png").write_bytes(_png((40, 80, 120)))
    (inputs / "reference.png").write_bytes(_png((200, 30, 30), size=512))

    report = q.run_qwen21_live_qualification(
        resolved,
        f"{run_dir}/input/source.png",
        f"{run_dir}/base",
        prompt="Paint the mug cobalt blue.",
        seed=11,
        reference_images=(f"{run_dir}/input/reference.png",),
        reference_prompt="Put the emblem from the reference image on the mug.",
        resource_inventory_probe=_probe,
    )

    assert [case.name for case in report.cases] == ["instruction", "reference"]
    assert report.reference_files == ("reference-0.png",)
    assert report.cases[1].reference_sha256s == report.reference_sha256s
    path = project_root / run_dir / "base" / q.BASE_REPORT
    assert q.validate_qwen21_qualification_report(resolved, path) == report
    (project_root / run_dir / "base" / "reference-0.png").write_bytes(_png((1, 2, 3), size=512))
    with pytest.raises(q.Qwen21QualificationError, match="changed"):
        q.validate_qwen21_qualification_report(resolved, path)


class TwoReferenceAdapter(FakeAdapter):
    """Test double whose real backend admits the dev profile's two references."""

    def _backend(self, torch: Any = None) -> Qwen21ReferenceEditBackend:
        base = super()._backend(torch)
        config = replace(
            with_references(base.config),
            reference_hard_limit=2,
            reference_soft_limit=2,
            max_total_reference_pixels=3_145_728,
        )
        return Qwen21ReferenceEditBackend(
            config,
            pipeline_loader=lambda _config: (
                QwenPipeline(),
                torch if torch is not None else fake_torch(),
            ),
            tokenizer_loader=_tokenizer_loader,
        )


def test_dev_base_runner_counts_the_two_references_in_the_position_budget(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2 P4b: the dev listener's N = 2 references raise the recorded RoPE frames."""

    loaded = _dev_settings(project_root, references=True)
    local = loaded.settings.editor.local_services["qwen-image"]
    assert local.reference_hard_limit == 2 and local.reference_evaluation_enabled
    resolved = q._route_resolved(loaded, local)
    monkeypatch.setattr(q, "EditorProcessAdapter", lambda _config: TwoReferenceAdapter(project_tmp))
    inputs = project_root / run_dir / "input"
    inputs.mkdir(parents=True)
    (inputs / "source.png").write_bytes(_png((40, 80, 120), size=_profile_size(resolved)))
    sizes = ((512, 512), (640, 320))
    names = []
    for index, size in enumerate(sizes):
        (inputs / f"reference-{index}.png").write_bytes(_png((200, 30, 30 + index), size=size))
        names.append(f"{run_dir}/input/reference-{index}.png")
    report = q.run_qwen21_live_qualification(
        resolved,
        f"{run_dir}/input/source.png",
        f"{run_dir}/base",
        prompt="Paint the mug cobalt blue.",
        seed=11,
        reference_images=tuple(names),
        reference_prompt="Put the emblems from the reference images on the mug.",
        resource_inventory_probe=_probe,
    )

    instruction, reference = report.cases
    assert instruction.position_budget.condition_count == 1
    assert reference.position_budget.condition_count == 3
    assert reference.position_budget.condition_frames > instruction.position_budget.condition_frames
    assert reference.position_budget.target_frame == (
        reference.position_budget.text_tokens + reference.position_budget.condition_frames
    )
    assert report.reference_files == ("reference-0.png", "reference-1.png")
    path = project_root / run_dir / "base" / q.BASE_REPORT
    assert q.validate_qwen21_qualification_report(resolved, path) == report
    with pytest.raises(q.Qwen21QualificationError, match="reference hard limit"):
        q.run_qwen21_live_qualification(
            resolved,
            f"{run_dir}/input/source.png",
            f"{run_dir}/base-two",
            prompt="Paint the mug cobalt blue.",
            seed=11,
            reference_images=tuple(names[:1]),
            reference_prompt="Put the emblems from the reference images on the mug.",
            resource_inventory_probe=_probe,
        )


@pytest.mark.parametrize("silent_after_run", [False, True])
def test_base_runner_records_a_case_failure_and_closes_the_adapter(
    project_root: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    silent_after_run: bool,
) -> None:
    def failing_case(*_args: Any) -> Any:
        if silent_after_run:
            monkeypatch.setattr(q, "_gpu_memory_snapshot", lambda _ids: [])
        raise RuntimeError("child failed")

    monkeypatch.setattr(q, "_run_base_case", failing_case)
    source = project_root / run_dir / "input" / "source.png"
    source.parent.mkdir(parents=True)
    source.write_bytes(_png((40, 80, 120), size=_profile_size(qwen_resolved)))
    with pytest.raises(q.Qwen21QualificationError, match="base qualification failed"):
        q.run_qwen21_live_qualification(
            qwen_resolved,
            f"{run_dir}/input/source.png",
            f"{run_dir}/base",
            prompt="Paint the mug cobalt blue.",
            seed=7,
            resource_inventory_probe=_probe,
        )
    failure = json.loads(
        (project_root / run_dir / "base" / q.BASE_FAILURE).read_text(encoding="utf-8")
    )
    assert failure["passed"] is False and failure["error_type"] == "RuntimeError"
    assert failure["failed_check"] != "resource_sampling"
    assert failure["resource_returned"] is not silent_after_run
    assert fakes[0].closed
    assert not (project_root / run_dir / "base" / q.BASE_REPORT).exists()


def _capability_client(
    monkeypatch: pytest.MonkeyPatch, status: int, body: bytes
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, content=body, headers={"content-type": "application/json"})

    def client(**kwargs: Any) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(handler), **kwargs)

    # Replace only the module reference, so the real httpx.Client stays untouched.
    monkeypatch.setattr(q, "httpx", SimpleNamespace(Client=client))
    return seen


def test_wrong_capability_probe_requires_a_pre_admission_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capabilities = q._base_capabilities(
        QWEN_IDENTITY, "c" * 64, 0, False, reference_manifest_required=True
    )
    request = q.qwen21_request(
        "qwen-http-a",
        _png((40, 80, 120), size=256),
        ImageSize(width=256, height=256),
        capabilities,
        prompt="Paint the mug blue.",
        seed=1,
    )
    rejection = json.dumps({"error": {"code": "capability_mismatch", "retryable": False}}).encode()
    seen = _capability_client(monkeypatch, 422, rejection)
    q._require_wrong_capability_rejection("http://127.0.0.1:1/v1", request, 1.0)
    assert seen[0].url.path == "/v1/edit"
    assert b'name="mask"' not in seen[0].read()  # Qwen requests never carry a mask part.

    _capability_client(monkeypatch, 200, b'{"error": {}}')
    with pytest.raises(q.Qwen21QualificationError, match="not rejected"):
        q._require_wrong_capability_rejection("http://127.0.0.1:1/v1", request, 1.0)
    _capability_client(monkeypatch, 422, b"not json")
    with pytest.raises(q.Qwen21QualificationError, match="response is invalid"):
        q._require_wrong_capability_rejection("http://127.0.0.1:1/v1", request, 1.0)


def test_gpu_and_process_helpers_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "_gpu_memory_snapshot", lambda _ids: [])
    with pytest.raises(q.Qwen21QualificationError, match="unavailable"):
        q._gpu_sample(0)

    monkeypatch.setattr(q, "_gpu_memory_snapshot", _gpu)
    baseline = q._gpu_sample(0)
    assert (
        q._await_gpu_return_seconds(
            0,
            baseline,
            0.0,
            qualification=TEST_QUALIFICATION,
            misses=MissedSamples(0),
        )
        == baseline
    )

    class OwnedAdapter(q.EditorProcessAdapter):
        def __init__(self) -> None:
            pass

        def _owned_process_ids(self) -> tuple[int, ...]:
            return (11, 12)

    registry = SimpleNamespace(resolve=lambda _backend_id: OwnedAdapter())
    other = SimpleNamespace(resolve=lambda _backend_id: object())
    service = SimpleNamespace(_registries={0: registry, 1: other})
    assert q._service_process_ids(service) == (11, 12)  # type: ignore[arg-type]


def test_source_and_evidence_helpers_reject_bad_inputs(project_root: Path, run_dir: str) -> None:
    backend = SimpleNamespace(
        source_min_side=256,
        source_max_side=1024,
        source_max_pixels=1_048_576,
        source_size_multiple=32,
    )
    with pytest.raises(q.Qwen21QualificationError, match="outside the profile geometry"):
        q._normalize_source(_png((1, 2, 3), size=2048), backend)  # type: ignore[arg-type]
    with pytest.raises(q.Qwen21QualificationError, match="cannot be decoded"):
        q._decode_rgb(b"not an image")
    with pytest.raises(TypeError):
        q._json_default(object())
    directory = project_root / run_dir
    directory.mkdir(parents=True)
    evidence = directory / "evidence.bin"
    evidence.write_bytes(b"evidence")
    q._require_file_sha(project_root, evidence, hashlib.sha256(b"evidence").hexdigest())
    with pytest.raises(q.Qwen21QualificationError, match="changed"):
        q._require_file_sha(project_root, evidence, "0" * 64)


def _bound_qwen_route(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    monkeypatch: pytest.MonkeyPatch,
    *,
    http_output: str,
) -> tuple[dict[str, Any], Any, Path, Path]:
    """Run the fake base and service stages and bind them into a dev payload copy."""

    source = project_root / run_dir / "input" / "source.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(_png((40, 80, 120), size=_profile_size(qwen_resolved)))
    q.run_qwen21_live_qualification(
        qwen_resolved,
        f"{run_dir}/input/source.png",
        f"{run_dir}/base",
        prompt="Paint the mug cobalt blue.",
        seed=7,
        resource_inventory_probe=_probe,
    )
    base_path = project_root / run_dir / "base" / q.BASE_REPORT
    monkeypatch.setattr(
        q,
        "editor_service_for_concurrency_qualification_from_settings",
        _qualification_service(project_tmp, QWEN_IDENTITY),
    )
    q.run_qwen21_service_concurrency_qualification(
        qwen_resolved,
        base_path,
        f"{run_dir}/service",
        prompts=("Paint the mug cobalt blue.", "Paint the mug bright red."),
        seeds=(7, 8),
        resource_inventory_probe=_probe,
    )
    service_path = project_root / run_dir / "service" / q.SERVICE_REPORT
    payload = _dev_payload(project_root)
    managed = payload["editor"]["local_services"]["qwen-image"]["service"]
    managed["capability_evidence_path"] = f"./{run_dir}/base/{q.BASE_REPORT}"
    managed["capability_evidence_sha256"] = _sha(base_path)
    managed["concurrency_evidence_path"] = f"./{run_dir}/service/{q.SERVICE_REPORT}"
    managed["concurrency_evidence_sha256"] = _sha(service_path)
    route = payload["editor"]["services"]["qwen-image"]
    route["http_qualification"]["output_directory"] = f"./{run_dir}/{http_output}"
    bound = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    return payload, bound, base_path, service_path


def test_qualification_environment_scopes_temp_and_caches(
    project_root: Path, qwen_resolved: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", None)
    previous = os.environ.get("TEMP")
    with q.qualification_environment(qwen_resolved):
        scoped = Path(tempfile.gettempdir()).resolve()
        assert scoped.is_relative_to(project_root.resolve())
        assert scoped.name == "qwen-image-editor"
        assert Path(os.environ["HF_HOME"]).resolve().is_relative_to(project_root.resolve())
    assert os.environ.get("TEMP") == previous
    assert tempfile.tempdir is None

    @contextlib.contextmanager
    def unscoped(_resolved: object, _service_id: str) -> Iterator[None]:
        yield

    outside = str(project_root.resolve().parent)
    monkeypatch.setattr(q, "managed_runtime_environment", unscoped)
    monkeypatch.setattr(q, "tempfile", SimpleNamespace(tempdir=None, gettempdir=lambda: outside))
    with (
        pytest.raises(q.Qwen21QualificationError, match="temporary path escapes"),
        q.qualification_environment(qwen_resolved),
    ):
        pass
    serviceless = SimpleNamespace(
        project_paths=qwen_resolved.project_paths,
        settings=SimpleNamespace(
            editor=SimpleNamespace(local_for_route=lambda _route: SimpleNamespace(service=None)),
            qualification=TEST_QUALIFICATION,
        ),
    )
    with (
        pytest.raises(q.Qwen21QualificationError, match="service identity"),
        q.qualification_environment(serviceless, "qwen-image"),
    ):
        pass


def _shifted(candidate: dict[str, Any], frames: int) -> dict[str, Any]:
    """A copy whose budget counts ``frames`` more condition frames, still self-consistent."""

    changed = json.loads(json.dumps(candidate))
    changed["position_budget"]["condition_frames"] += frames
    changed["position_budget"]["target_frame"] += frames
    return changed


@pytest.mark.parametrize("kind", ["base", "service"])
def test_a_report_json_file_read_revalidates_nested_geometry(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    from test_qwen_condition_size import observation, plan

    # Build new, test-owned reports with the existing labelled process/resource
    # doubles. This tests the file codec, not qualification or historical rebinding.
    _, _, base_path, service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
    )
    payload = json.loads((base_path if kind == "base" else service_path).read_bytes())
    base = json.loads(base_path.read_bytes())
    sizes = ((base["source_width"], base["source_height"]),)
    geometry = observation(plan("match_output", sizes)).model_dump(mode="json")
    if kind == "base":
        payload["condition_size_policy"] = "match_output"
        payload["cases"][0]["qwen_geometry"] = geometry
        model = q.Qwen21QualificationReport
    else:
        for candidate in payload["candidates"]:
            candidate["qwen_geometry"] = geometry
            candidate["source_sha256"] = base["source_sha256"]
        model = q.Qwen21ServiceReport
    path = project_tmp / f"array-{kind}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    expected = model.model_validate_json(path.read_bytes())
    assert q._read_model(path, model) == expected


def _without(payload: dict[str, Any], **updates: Any) -> dict[str, Any]:
    changed = json.loads(json.dumps(payload))
    changed.update(updates)
    return changed


def test_report_models_reject_untruthful_claims(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _payload, _bound, base_path, service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
    )
    base = json.loads(base_path.read_text(encoding="utf-8"))
    q.Qwen21QualificationReport.model_validate(base)
    instruction = base["cases"][0]
    budget = instruction["position_budget"]
    reference = {
        **instruction,
        "name": "reference",
        "request_id": "qwen-base-reference",
        "reference_sha256s": ["d" * 64],
        "position_budget": {
            **budget,
            "condition_count": 2,
            "condition_frames": 2 * budget["condition_frames"],
            "target_frame": budget["text_tokens"] + 2 * budget["condition_frames"],
        },
        "output_file": "candidate-reference.png",
        "provenance_file": "provenance-reference.json",
    }
    base_cases: tuple[tuple[dict[str, Any], str], ...] = (
        (_without(base, artifact_manifest_sha256s=["0" * 64] * 4), "artifact identity"),
        (
            _without(base, reference_files=["reference-0.png"], reference_sha256s=["d" * 64]),
            "cases are incomplete",
        ),
        (
            _without(
                base,
                reference_files=["reference-0.png"],
                reference_sha256s=[],
                cases=[instruction, reference],
            ),
            "references are inconsistent",
        ),
        (
            # R2 P4a: a reference case whose budget counts no reference frames.
            _without(
                base,
                reference_files=["reference-0.png"],
                reference_sha256s=["d" * 64],
                cases=[
                    instruction,
                    {**reference, "position_budget": {**budget, "condition_count": 2}},
                ],
            ),
            "did not count its reference frames",
        ),
        (
            _without(base, cases=[{**instruction, "mean_absolute_error": 0.1}]),
            "bound source edit",
        ),
        (
            _without(base, after_gpu={**base["after_gpu"], "memory_used_mib": 4096}),
            "did not return",
        ),
        (
            _without(base, peak_gpu_used_mib=0, cases=[{**instruction, "peak_gpu_used_mib": 10}]),
            "peak VRAM",
        ),
    )
    for changed, message in base_cases:
        with pytest.raises(ValueError, match=message):
            q.Qwen21QualificationReport.model_validate(changed)

    service = json.loads(service_path.read_text(encoding="utf-8"))
    q.Qwen21ServiceReport.model_validate(service)
    first, second = service["callers"]
    late = {**second, "submitted_monotonic": first["completed_monotonic"] + 1.0}
    late["completed_monotonic"] = late["submitted_monotonic"] + 1.0
    shared = [dict(item) for item in service["candidates"]]
    shared[1]["candidate_image_id"] = shared[0]["candidate_image_id"]
    service_cases: tuple[tuple[dict[str, Any], str], ...] = (
        (
            _without(service, callers=[first, {**second, "outcome": "deadline_exceeded"}]),
            "incomplete",
        ),
        (_without(service, callers=[first, late]), "did not overlap"),
        (
            _without(
                service, batches=[{**service["batches"][0], "request_ids": ["qwen-service-a"]}]
            ),
            "did not coalesce",
        ),
        (_without(service, candidates=shared), "incomplete or shared"),
    )
    for changed, message in service_cases:
        with pytest.raises(ValueError, match=message):
            q.Qwen21ServiceReport.model_validate(changed)


def test_report_file_validators_fail_closed_on_stale_or_foreign_evidence(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload, bound, base_path, service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
    )
    local = qwen_resolved.settings.editor.local
    wider = q._route_resolved(
        qwen_resolved,
        local.model_copy(
            update={
                "source_max_side": local.source_max_side + local.source_size_multiple,
                "source_max_pixels": local.source_max_pixels * 2,
            }
        ),
    )
    with pytest.raises(q.Qwen21QualificationError, match="geometry exceeds"):
        q.validate_qwen21_qualification_report(wider, base_path)
    referenced = q._route_resolved(
        qwen_resolved,
        local.model_copy(update={"reference_evaluation_enabled": True, "reference_hard_limit": 1}),
    )
    with pytest.raises(q.Qwen21QualificationError, match="references differ"):
        q.validate_qwen21_qualification_report(referenced, base_path)
    with pytest.raises(q.Qwen21QualificationError, match="not independent"):
        q.validate_qwen21_service_report(qwen_resolved, base_path, base_path)

    with monkeypatch.context() as scoped:
        scoped.setattr(q, "_service_config_sha256", lambda _resolved: "f" * 64)
        with pytest.raises(q.Qwen21QualificationError, match="service evidence is stale"):
            q.validate_qwen21_service_report(qwen_resolved, base_path, service_path)
    with monkeypatch.context() as scoped:
        scoped.setattr(q, "_base_config_sha256", lambda *_args: "d" * 64)
        with pytest.raises(q.Qwen21QualificationError, match="base report is stale"):
            q.validate_qwen21_qualification_report(qwen_resolved, base_path)

    narrowed = json.loads(json.dumps(payload))
    narrowed["editor"]["local_services"]["qwen-image"]["max_concurrent_requests"] = 3
    with pytest.raises(q.Qwen21QualificationError, match="policy or qualified topology"):
        q.load_qwen21_route_binding(
            resolve_runtime_settings(RuntimeSettings.model_validate(narrowed), project_root),
            "qwen-image",
        )
    tampered = json.loads(json.dumps(payload))
    tampered["editor"]["local_services"]["qwen-image"]["service"]["concurrency_evidence_sha256"] = (
        "0" * 64
    )
    with pytest.raises(q.Qwen21QualificationError, match="evidence is invalid"):
        q.load_qwen21_route_binding(
            resolve_runtime_settings(RuntimeSettings.model_validate(tampered), project_root),
            "qwen-image",
        )
    assert q.load_qwen21_route_binding(bound, "qwen-image").route_id == "qwen-image"

    report = q.validate_qwen21_service_report(qwen_resolved, base_path, service_path)
    candidate = service_path.parent / report.candidates[0].output_file
    candidate.write_bytes(candidate.read_bytes() + b"x")
    with pytest.raises(q.Qwen21QualificationError, match="candidate changed"):
        q.validate_qwen21_service_report(qwen_resolved, base_path, service_path)


class _FakeServedProcess:
    """Test double of the owned ``serve-editor`` child."""

    pid = 4242

    def __init__(self, exit_code: int | None = None) -> None:
        self.returncode = exit_code

    def poll(self) -> int | None:
        return self.returncode


class _FakeJob:
    def __init__(self, process: _FakeServedProcess) -> None:
        self.process = process
        self.closed = False
        self.spawned: list[dict[str, Any]] = []

    def spawn_project_python(self, **options: Any) -> _FakeServedProcess:
        self.spawned.append(options)
        return self.process

    def process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def close(self) -> None:
        self.closed = True


def _fake_http_boundary(
    monkeypatch: pytest.MonkeyPatch,
    project_tmp: Path,
    bound: Any,
    binding: q.Qwen21RouteBinding,
    process: _FakeServedProcess,
    *,
    admission_times: bool = True,
    adapter_type: type[FakeAdapter] = FakeAdapter,
) -> list[_FakeJob]:
    """Replace the child, service-info and multipart client with labelled test doubles."""

    import image_correction.editor_client as editor_client_module

    jobs: list[_FakeJob] = []

    def job() -> _FakeJob:
        created = _FakeJob(process)
        jobs.append(created)
        return created

    local = bound.settings.editor.local_for_route(binding.route_id)
    # The block the real listener serves as ``capacity`` (it omits the warm-pool policy).
    capacity = q.editor_capacity_wire(
        q.editor_service_config_from_settings(
            q._route_resolved(bound, local), capabilities=binding.capabilities
        )
    )
    completed: list[str] = []
    lock = threading.Lock()

    def service_info(_base_url: str, _timeout: float) -> dict[str, Any]:
        settled = len(completed) >= 2
        count = len(completed) if settled else 0
        return {
            "status": "configured",
            "server_pid": 4242,
            "capabilities": binding.capabilities.model_dump(mode="json"),
            "capacity": json.loads(json.dumps(capacity)),
            "concurrency": {
                "admitted": count,
                "completed": count,
                "rejected": 0,
                "max_batch_size": 2 if settled else 0,
                "active_batches": 0,
                "queue_depth": 0,
                "worker_count": 0,
            },
            "lifecycle": {"cleanup_verified": True},
            "model_resident": False,
            "recent_batches": (
                [
                    {
                        "slot": 0,
                        "request_ids": sorted(q.HTTP_CALLER_IDS),
                        "started_monotonic": 1.0,
                        "ended_monotonic": 2.0,
                        "outcome": "completed",
                        **({"admitted_monotonic": [0.5, 0.75]} if admission_times else {}),
                    }
                ]
                if settled
                else []
            ),
        }

    class Client:
        def __init__(self, _config: object) -> None:
            pass

        def __enter__(self) -> Client:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def edit(self, request: Any) -> EditorResult:
            with lock:
                result = adapter_type(project_tmp).edit_batch((EditorWorkItem(request),))[0]
                completed.append(request.request_id)
            return result

    def stop(owned: _FakeServedProcess, _job: object, _timeout: float) -> None:
        owned.returncode = 0

    monkeypatch.setattr(q, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(q, "WindowsJob", job)
    monkeypatch.setattr(q, "project_editor_python", lambda _root: Path("python"))
    monkeypatch.setattr(q, "project_editor_environment", lambda _config: {})
    monkeypatch.setattr(q, "_creation_flags", lambda: 0)
    monkeypatch.setattr(q, "_sample_owned", lambda *args, **_kw: args[-1].append(2_000_000))
    monkeypatch.setattr(q, "_service_info", service_info)
    monkeypatch.setattr(q, "_require_wrong_capability_rejection", lambda *_args: None)
    monkeypatch.setattr(q, "_stop_owned", stop)
    monkeypatch.setattr(q, "_owned_tree_gone", lambda _pid, _job: True)
    monkeypatch.setattr(editor_client_module, "EditorExternalClient", Client)
    return jobs


@pytest.fixture
def rental_http(
    project_root: Path,
    project_tmp: Path,
    tmp_path: Path,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """Real L40S profile and current base/service reports, with explicitly doubled inference."""

    from image_correction import vast_host
    from image_correction.vast_flow_profile import DEFAULT_SPEC
    from scripts.vast import qualify_qwen_http as adapter

    root = tmp_path.resolve()
    run = "runs/vast/this-rental"
    rental = root / run
    rental.mkdir(parents=True)
    host = vast_host.load_host_profile(project_root / "configs/vast/l40s-host.json")
    config = root / "configs/evaluation/vast-l40s.local.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        vast_host.render_vast_profile(
            (project_root / "configs/dev.yaml").read_text(encoding="utf-8"), host
        ),
        encoding="utf-8",
    )
    spec = root / DEFAULT_SPEC
    spec.parent.mkdir(parents=True)
    shutil.copyfile(project_root / DEFAULT_SPEC, spec)
    loaded = load_runtime_settings(config, root)
    local = loaded.settings.editor.local_services["qwen-image"]
    assert local.transformer_artifact_manifest_path is not None
    manifest = root / local.transformer_artifact_manifest_path
    manifest.parent.mkdir(parents=True)
    shutil.copyfile(project_root / local.transformer_artifact_manifest_path, manifest)
    resolved = q._route_resolved(loaded, local)
    source = root / host.inputs["source_image"]
    source.parent.mkdir(parents=True)
    source.write_bytes(_png((40, 80, 120), size=_profile_size(resolved)))
    references = tuple(root / host.inputs[f"reference_image_{i}"] for i in range(2))
    for index, reference in enumerate(references):
        reference.parent.mkdir(parents=True, exist_ok=True)
        reference.write_bytes(_png((200, 30, index), size=512))

    # Resource inventory and GPU readings are synthetic L40S-size values.
    def probe(_timeout: float, include_gpus: bool) -> ResourceInventory:
        return ResourceInventory(
            host=HostMemory(128 * GIB, 120 * GIB),
            devices=(DeviceMemory(0, 46068 * 2**20, 46068 * 2**20),) if include_gpus else (),
        )

    def gpu(_ids: Sequence[int]) -> list[dict[str, object]]:
        return [{**_gpu(_ids)[0], "memory_total_mib": 46068}]

    monkeypatch.setattr(q, "_gpu_memory_snapshot", gpu)
    monkeypatch.setattr(q, "EditorProcessAdapter", lambda _config: TwoReferenceAdapter(project_tmp))
    monkeypatch.setattr(
        q,
        "_position_budgets",
        lambda _backend, requests: {
            request.request_id: q.Qwen21PositionBudgetEvidence.from_budget(
                TwoReferenceAdapter(project_tmp).qwen_position_budget(request),
                1 + len(request.references),
            )
            for request in requests
        },
    )
    q.run_qwen21_live_qualification(
        resolved,
        source,
        rental / "qwen-base",
        prompt=host.prompts["qwen_prompt"],
        seed=7,
        reference_images=references,
        reference_prompt=host.prompts["qwen_reference_prompt"],
        resource_inventory_probe=probe,
    )
    base_path = rental / "qwen-base" / q.BASE_REPORT
    monkeypatch.setattr(
        q,
        "editor_service_for_concurrency_qualification_from_settings",
        _qualification_service(project_tmp, QWEN_IDENTITY),
    )
    q.run_qwen21_service_concurrency_qualification(
        resolved,
        base_path,
        rental / "qwen-service",
        prompts=(host.prompts["qwen_prompt"], host.prompts["qwen_prompt_b"]),
        seeds=(7, 8),
        resource_inventory_probe=probe,
    )
    service_path = rental / "qwen-service" / q.SERVICE_REPORT
    # Independently calculate the expected child/report identity from the actual typed profile.
    payload = loaded.settings.model_dump(mode="python")
    local_service = payload["editor"]["local_services"]["qwen-image"]["service"]
    local_service.update(
        capability_evidence_path=f"./{run}/qwen-base/{q.BASE_REPORT}",
        capability_evidence_sha256=_sha(base_path),
        concurrency_evidence_path=f"./{run}/qwen-service/{q.SERVICE_REPORT}",
        concurrency_evidence_sha256=_sha(service_path),
    )
    route = payload["editor"]["services"]["qwen-image"]
    route["http_qualification"]["output_directory"] = f"./{run}/qwen-http"
    route["http_evidence_path"] = route["http_evidence_sha256"] = None
    expected = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    binding = q.load_qwen21_route_binding(expected, "qwen-image")
    jobs = _fake_http_boundary(
        monkeypatch,
        project_tmp,
        expected,
        binding,
        _FakeServedProcess(),
        adapter_type=TwoReferenceAdapter,
    )
    # The synthetic project fixture has no installed virtual environment. The CLI owner
    # executes from the project's actual venv in production.
    monkeypatch.setattr(adapter, "_require_project_environment", lambda _resolved: None)
    step = next(step for step in host.steps if step.step_id == "plan-qwen-http")
    context = {
        "python": sys.executable,
        "root": str(root),
        "config": str(config),
        "run_dir": run,
        "qwen_prompt": host.prompts["qwen_prompt"],
        "qwen_reference_prompt": host.prompts["qwen_reference_prompt"],
        "seed_a": "7",
        "seed_b": "8",
    }
    args = vast_host.format_command(step.command, context)[4:]
    return SimpleNamespace(
        root=root,
        rental=rental,
        config=config,
        original=config.read_bytes(),
        args=args,
        expected=expected,
        binding=binding,
        route=route,
        base_path=base_path,
        service_path=service_path,
        references=references,
        jobs=jobs,
        payload=payload,
    )


@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "alternate",
        "cancel",
        "cancel_commit",
        "changed",
        "changed_report",
        "collision",
        "cleanup",
        "late_signal",
    ],
)
def test_vast_qwen_http_publication_and_real_consumers(
    rental_http: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    from image_correction.managed_service_server import (
        ManagedServiceServerError,
        serve_editor_service,
    )
    from image_correction.vast_flow_profile import DEFAULT_SPEC
    from scripts.vast import qualify_images_edit
    from scripts.vast import qualify_qwen_http as adapter

    case = rental_http
    output = case.rental / "qwen-http"
    if mode == "alternate":
        output = case.rental / "approved-alternate"
        spec_path = case.root / DEFAULT_SPEC
        spec = json.loads(spec_path.read_bytes())
        row = next(row for row in spec["evidence"]["qwen"] if row["id"] == "qwen-http")
        row["report"] = f"approved-alternate/{q.HTTP_REPORT}"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        case.route["http_qualification"]["output_directory"] = (
            f"./{output.relative_to(case.root).as_posix()}"
        )
        case.expected = resolve_runtime_settings(
            RuntimeSettings.model_validate(case.payload), case.root
        )
    expected_digest = q.http_configuration_sha256(case.expected, case.binding)
    loaded_children = []
    owned_spawn = _FakeJob.spawn_project_python

    def spawn(job: _FakeJob, **options: Any) -> _FakeServedProcess:
        argv = options["argv"]
        child = load_runtime_settings(argv[argv.index("--config") + 1], case.root)
        binding = q.load_qwen21_route_binding(child, "qwen-image")
        assert binding == case.binding
        assert q.http_configuration_sha256(child, binding) == expected_digest
        assert child.component_paths["editor_route:qwen-image:http_output"] == output
        assert child.settings.editor.services["qwen-image"].http_evidence_path is None
        assert not output.exists()
        with pytest.raises(q.Qwen21QualificationError, match="HTTP evidence is invalid"):
            q.validate_qwen21_http_report(child, binding)
        loaded_children.append(child)
        return owned_spawn(job, **options)

    monkeypatch.setattr(_FakeJob, "spawn_project_python", spawn)
    run = q.run_qwen21_http_qualification
    reports = []

    def exercise(parent: Any, **kwargs: Any) -> q.Qwen21HttpReport:
        assert q.http_configuration_sha256(parent, case.binding) == expected_digest
        attempt = parent.component_paths["editor_route:qwen-image:http_output"]
        assert attempt.parent == output.parent and attempt != output
        report = run(parent, **kwargs)
        reports.append(report)
        assert case.jobs[0].closed and not output.exists()
        if mode == "cancel":
            signal.raise_signal(signal.SIGTERM)
        elif mode == "changed":
            (attempt / report.candidates[0].output_file).write_bytes(b"changed")
        elif mode == "collision":
            output.mkdir()
            (output / "existing").write_bytes(b"owned by another attempt")
        return report

    monkeypatch.setattr(q, "run_qwen21_http_qualification", exercise)
    if mode in {"cancel_commit", "changed_report"}:
        validate = q.validate_qwen21_http_report

        def then_change(*args: Any) -> q.Qwen21HttpReport:
            report = validate(*args)
            if mode == "cancel_commit":
                signal.raise_signal(signal.SIGTERM)
            else:
                parent = args[0]
                path = parent.component_paths["editor_route:qwen-image:http_evidence"]
                path.write_bytes(b"changed after reader")
            return report

        monkeypatch.setattr(q, "validate_qwen21_http_report", then_change)
    unlink = Path.unlink
    if mode == "cleanup":

        def refuse_cleanup(path: Path, *args: Any, **kwargs: Any) -> None:
            if path.name.startswith(".vast-qwen-http-"):
                raise PermissionError("synthetic staging cleanup failure")
            unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", refuse_cleanup)
    if mode == "late_signal":
        commit = adapter._rename_without_replace

        def then_signal(*args: Any) -> None:
            commit(*args)
            signal.raise_signal(signal.SIGTERM)

        monkeypatch.setattr(adapter, "_rename_without_replace", then_signal)
    status = adapter.main(case.args)
    assert case.config.read_bytes() == case.original
    staged = list(case.config.parent.glob(".vast-qwen-http-*.local.yaml"))
    if mode == "cleanup":
        assert len(staged) == 1
        unlink(staged[0])
    else:
        assert not staged
    assert len(loaded_children) == len(reports) == 1
    if mode in {"cancel", "cancel_commit", "changed", "changed_report", "collision", "cleanup"}:
        expected = 128 + signal.SIGTERM if mode in {"cancel", "cancel_commit"} else 2
        assert status == expected
        assert not (output / q.HTTP_REPORT).exists()
        assert len(list(case.rental.glob(".qwen-http-attempt-*"))) == 1
        if mode == "collision":
            assert (output / "existing").read_bytes() == b"owned by another attempt"
        return

    assert status == 0
    assert not list(case.rental.glob(".qwen-http-attempt-*"))
    report = reports[0]
    assert report.exercised_reference_count == 2
    assert report.reference_case is not None
    assert report.reference_case.reference_sha256s == case.binding.reference_sha256s
    assert (
        report.prompt_sha256
        == hashlib.sha256(case.args[case.args.index("--prompt") + 1].strip().encode()).hexdigest()
    )
    assert tuple(candidate.seed for candidate in report.candidates) == (7, 8)
    assert report.reference_case.seed == 7
    canonical = output / q.HTTP_REPORT
    summary = json.loads(capsys.readouterr().out)
    assert summary["report_sha256"] == _sha(canonical)
    assert summary["report"] == canonical.relative_to(case.root).as_posix()
    assert report.configuration_sha256 == expected_digest

    with qualify_images_edit._staged_profile(
        case.root,
        case.config,
        case.rental,
        case.rental / "qwen-images-edit",
        "qwen-image-images-edit",
        case.references,
    ) as (config, _output, refs):
        assert len(refs) == 2
        consumer = load_runtime_settings(config, case.root)
        binding = q.load_qwen21_route_binding(consumer, "qwen-image")
        assert binding == case.binding
        assert q.validate_qwen21_http_report(consumer, binding) == report
        assert consumer.component_paths["editor_route:qwen-image:http_output"] == output
        foreign = consumer.settings.model_dump(mode="python")
        foreign["editor"]["services"]["qwen-image"]["http_qualification"]["output_directory"] = (
            f"./{case.rental.relative_to(case.root).as_posix()}/foreign"
        )
        wrong_output = resolve_runtime_settings(RuntimeSettings.model_validate(foreign), case.root)
        with pytest.raises(q.Qwen21QualificationError, match="HTTP evidence is invalid"):
            q.validate_qwen21_http_report(wrong_output, binding)

        if mode in {"success", "alternate"}:
            _assert_ordinary_flow_reads_current_http_proof(case, report)

        class ReachedServiceFactoryError(Exception):
            pass

        def factory(*_args: Any) -> Any:
            raise ReachedServiceFactoryError

        monkeypatch.setattr(q, "qwen21_service_from_settings", factory)
        # The real ordinary listener's admission must reach the service factory only with proof.
        with pytest.raises(ReachedServiceFactoryError):
            serve_editor_service(consumer, service_id=binding.managed_service_id)
        candidate = canonical.parent / report.reference_case.output_file
        candidate.write_bytes(b"changed")
        with pytest.raises(ManagedServiceServerError, match="Qwen-Image route evidence is invalid"):
            serve_editor_service(consumer, service_id=binding.managed_service_id)


def _assert_ordinary_flow_reads_current_http_proof(case: Any, report: q.Qwen21HttpReport) -> None:
    from image_correction import vast_flow_profile as vfp
    from image_correction.config import load_profile_yaml
    from tests.support.generation_polarity import (
        with_generation_admission,
        with_renderer_reuse_stand_in,
    )
    from tests.support.vlm_backend_profiles import bind_used_roles

    # The test profile lists the same labelled eligibility stand-ins as the renderer tests.
    # The Qwen route, transport and evidence configuration itself is the committed flow.
    base = case.config.with_name("test-ordinary-base.local.yaml")
    raw = load_profile_yaml(case.original.decode("utf-8"))
    base.write_text(
        vfp.dump_document(bind_used_roles(with_generation_admission(raw))), encoding="utf-8"
    )
    spec = vfp.load_spec(case.root)
    doc = spec.documents["edit-qwen-config"]
    repository = Path(__file__).resolve().parents[2]
    for relative in doc.overlays:
        path = case.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        overlay = load_profile_yaml((repository / relative).read_text(encoding="utf-8"))
        if path.name == "vast-edit.yaml":
            overlay = with_renderer_reuse_stand_in(overlay)
        path.write_text(vfp.dump_document(overlay), encoding="utf-8")
    document = vfp.build_document(
        case.root, doc, base_config=base.relative_to(case.root).as_posix()
    )
    rows = spec.evidence["qwen"]
    run_dir = case.rental.relative_to(case.root).as_posix()
    vfp.bind_qwen_http_output(document, rows, run_dir, route_id=case.binding.route_id)
    # The renderer's separately required Images Edit artifact is irrelevant to this HTTP reader.
    dummy = case.rental / "qwen-images-edit/images-edit-capability.json"
    dummy.parent.mkdir(parents=True)
    dummy.write_bytes(b'{"test":"synthetic Images Edit report"}')
    assert vfp.bind_evidence(document, rows, case.root, run_dir) == ([], [])
    ordinary = load_runtime_settings(
        base, case.root, encoded=vfp.dump_document(document).encode("utf-8")
    )
    binding = q.load_qwen21_route_binding(ordinary, "qwen-image")
    assert q.validate_qwen21_http_report(ordinary, binding) == report


@pytest.mark.parametrize("problem", ["missing", "linked", "foreign-route", "unbound"])
def test_vast_qwen_http_refuses_incomplete_or_foreign_rental_proofs(
    rental_http: Any, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    from image_correction.vast_flow_profile import DEFAULT_SPEC
    from scripts.vast import qualify_qwen_http as adapter

    case = rental_http
    original = load_runtime_settings(case.config, case.root)
    local_service = original.settings.editor.local_services["qwen-image"].service
    assert local_service is not None and local_service.concurrency_evidence_path is not None
    historical = case.root / local_service.concurrency_evidence_path
    assert historical != case.service_path
    historical.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(case.service_path, historical)
    if problem in {"missing", "linked"}:
        case.service_path.unlink()
        if problem == "linked":
            os.link(historical, case.service_path)
    else:
        spec_path = case.root / DEFAULT_SPEC
        spec = json.loads(spec_path.read_bytes())
        row = next(row for row in spec["evidence"]["qwen"] if row["id"] == "qwen-http")
        if problem == "foreign-route":
            row["path_key"] = "editor.services.flux2-klein.http_evidence_path"
        else:
            row["report"] = None
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(
        q,
        "run_qwen21_http_qualification",
        lambda *_args, **_kwargs: pytest.fail("missing current service proof reached the runner"),
    )
    assert adapter.main(case.args) == 2
    assert not (case.rental / "qwen-http").exists()
    assert not list(case.config.parent.glob(".vast-qwen-http-*.local.yaml"))


@pytest.mark.parametrize("problem", ["unconfirmed", "duplicate-confirm", "duplicate-route"])
def test_vast_qwen_http_cli_refuses_unapproved_or_ambiguous_requests(
    problem: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.vast import qualify_qwen_http as adapter

    args = [
        "--project-root",
        "root",
        "--config",
        "config",
        "--run-dir",
        "runs/vast/rental",
        "--route-id",
        "qwen-image",
        "--prompt",
        "prompt",
        "--reference-prompt",
        "reference",
        "--seed-a",
        "1",
        "--seed-b",
        "2",
        "--confirm-live",
    ]
    if problem == "unconfirmed":
        args.remove("--confirm-live")
    elif problem == "duplicate-confirm":
        args.append("--confirm-live")
    else:
        args.extend(["--route-id", "another"])
    monkeypatch.setattr(
        adapter, "_qualify", lambda *_args: pytest.fail("invalid CLI reached owner")
    )
    with pytest.raises(SystemExit) as caught:
        adapter.main(args)
    assert caught.value.code == 2


@pytest.mark.parametrize(
    ("check", "silent_after_run"),
    [("batch_admission", False), ("rejected", False), ("rejected", True)],
)
def test_http_runner_refuses_a_batch_without_caller_admission_times(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    check: str,
    silent_after_run: bool,
) -> None:
    """R2 P2-A: an observed batch without per-caller admission times publishes nothing.

    A sampler that is silent after the run never replaces the run's own failure.
    """

    _payload, bound, _base_path, _service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
    )
    binding = q.load_qwen21_route_binding(bound, "qwen-image")
    jobs = _fake_http_boundary(
        monkeypatch,
        project_tmp,
        bound,
        binding,
        _FakeServedProcess(),
        admission_times=check != "batch_admission",
    )
    if check == "rejected":
        original = q._service_info

        def corrupt(*args: Any, **kwargs: Any) -> Any:
            info = original(*args, **kwargs)
            if info["concurrency"]["admitted"]:
                info["concurrency"]["rejected"] = 1
                if silent_after_run:
                    monkeypatch.setattr(q, "_gpu_memory_snapshot", lambda _ids: [])
            return info

        monkeypatch.setattr(q, "_service_info", corrupt)
    with pytest.raises(q.Qwen21QualificationError, match="Qwen HTTP qualification failed"):
        q.run_qwen21_http_qualification(
            bound,
            config_path=Path("configs/dev.yaml"),
            route_id="qwen-image",
            prompt="Paint the mug cobalt blue.",
            reference_prompt=None,
            seed_a=1,
            seed_b=2,
        )
    assert jobs[0].closed
    output = project_root / run_dir / "http"
    failure = json.loads((output / q.HTTP_FAILURE).read_text(encoding="utf-8"))
    assert failure["error_reason"] == (
        "Qwen HTTP batch lacks caller admission times"
        if check == "batch_admission"
        else "Qwen HTTP scheduler or idle cleanup differs: rejected"
    )
    assert failure["failed_check"] == check
    assert failure["resource_returned"] is not silent_after_run
    assert not (output / q.HTTP_REPORT).exists()


@pytest.mark.parametrize(
    ("limit", "silent_phase"), [(0, "callers"), (50, "callers"), (50, "reference")]
)
def test_http_runner_refuses_a_caller_phase_without_one_answered_sample(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    silent_phase: str,
) -> None:
    """Answers from readiness or from an earlier phase never stand for a silent phase."""

    import image_correction.editor_client as editor_client_module
    import image_correction.flux2_private_http as flux_http

    plain_payload = _dev_payload

    def payload_with_limit(root: Path, *, references: bool = False) -> dict[str, Any]:
        payload = plain_payload(root, references=references)
        payload["qualification"]["max_consecutive_missed_samples"] = limit
        return payload

    monkeypatch.setattr(sys.modules[__name__], "_dev_payload", payload_with_limit)
    loaded = _dev_settings(project_root)
    resolved = q._route_resolved(loaded, loaded.settings.editor.local_services["qwen-image"])
    _payload, bound, _base_path, _service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, resolved, monkeypatch, http_output="http"
    )
    binding = q.load_qwen21_route_binding(bound, "qwen-image")
    real_sample_owned = q._sample_owned
    _fake_http_boundary(monkeypatch, project_tmp, bound, binding, _FakeServedProcess())
    monkeypatch.setattr(q, "_sample_owned", real_sample_owned)

    silent, missed, measured = threading.Event(), threading.Event(), threading.Event()
    answers: list[str] = []
    finished: list[str] = []
    lock = threading.Lock()

    def query(name: str, answer: Any, no_answer: Any) -> Any:
        if silent.is_set():
            missed.set()
            return no_answer
        answers.append(name)
        if set(answers) == {"rss", "gpu"}:
            measured.set()
        return answer

    monkeypatch.setattr(flux_http, "_gpu_memory_snapshot", lambda ids: query("gpu", _gpu(ids), []))
    monkeypatch.setattr(flux_http, "_process_tree_rss_bytes", lambda _ids: query("rss", 1024, None))

    class Client(editor_client_module.EditorExternalClient):  # type: ignore[misc, valid-type]
        def edit(self, request: Any) -> EditorResult:
            if silent_phase == "reference" and silent.is_set():
                missed.clear()
            # Return only after this phase has been sampled, answered or not.
            assert (missed if silent.is_set() else measured).wait(timeout=10)
            result = super().edit(request)
            with lock:
                finished.append(request.request_id)
                if len(finished) == 2:
                    silent.set()
            return result

    monkeypatch.setattr(editor_client_module, "EditorExternalClient", Client)
    real_exercise = q._exercise_http

    def exercise(
        route: Any, local: Any, requests: Any, reference: Any, *rest: Any, **options: Any
    ) -> Any:
        assert measured.is_set() and reference is None
        answers.clear()
        measured.clear()
        if silent_phase == "callers":
            silent.set()
        else:
            template = requests[min(requests)]
            reference = template.model_copy(update={"request_id": "qwen-http-reference"})
        return real_exercise(route, local, requests, reference, *rest, **options)

    monkeypatch.setattr(q, "_exercise_http", exercise)
    with pytest.raises(q.Qwen21QualificationError, match="Qwen HTTP qualification failed"):
        q.run_qwen21_http_qualification(
            bound,
            config_path=Path("configs/dev.yaml"),
            route_id="qwen-image",
            prompt="Paint the mug cobalt blue.",
            reference_prompt=None,
            seed_a=1,
            seed_b=2,
        )
    output = project_root / run_dir / "http"
    failure = json.loads((output / q.HTTP_FAILURE).read_text(encoding="utf-8"))
    assert failure["failed_check"] == "resource_sampling"
    assert failure["error_reason"] == (
        "Qwen HTTP resource samples never answered while callers ran"
        if limit
        else "Qwen HTTP process exceeded its resource budget"
    )
    assert failure["missed_process_tree_samples"] >= 1
    assert len(finished) == (3 if silent_phase == "reference" else 2)
    assert not (output / q.HTTP_REPORT).exists()


def test_http_runner_publishes_a_report_its_validator_accepts(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload, bound, _base_path, _service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="http"
    )
    binding = q.load_qwen21_route_binding(bound, "qwen-image")
    jobs = _fake_http_boundary(monkeypatch, project_tmp, bound, binding, _FakeServedProcess())
    report = q.run_qwen21_http_qualification(
        bound,
        config_path=Path("configs/dev.yaml"),
        route_id="qwen-image",
        prompt="Paint the mug cobalt blue.",
        reference_prompt=None,
        seed_a=1,
        seed_b=2,
    )
    assert report.scheduler_admitted == 2 and report.reference_case is None
    assert set(report.observed_batch.request_ids) == q.HTTP_CALLER_IDS
    assert report.process_tree_peak_rss_bytes == 2_000_000
    assert jobs[0].closed and "--serve-child" in jobs[0].spawned[0]["argv"]
    http_path = project_root / run_dir / "http" / q.HTTP_REPORT
    route = payload["editor"]["services"]["qwen-image"]
    route["http_evidence_path"] = f"./{run_dir}/http/{q.HTTP_REPORT}"
    route["http_evidence_sha256"] = _sha(http_path)
    served = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    assert q.validate_qwen21_http_report(served, binding) == report

    wire = json.loads(http_path.read_text(encoding="utf-8"))
    q.Qwen21HttpReport.model_validate(wire)
    candidate = wire["candidates"][0]
    wire_cases: tuple[tuple[dict[str, Any], str], ...] = (
        (_without(wire, callers=[wire["callers"][0]] * 2), "callers are incomplete"),
        (
            _without(
                wire,
                observed_batch={
                    **wire["observed_batch"],
                    "request_ids": ["qwen-http-a"],
                    "admitted_monotonic": wire["observed_batch"]["admitted_monotonic"][:1],
                },
            ),
            "did not coalesce",
        ),
        (
            _without(
                wire,
                observed_batch={
                    **wire["observed_batch"],
                    "admitted_monotonic": wire["observed_batch"]["admitted_monotonic"][:1],
                },
            ),
            "admission times are invalid",
        ),
        (_without(wire, scheduler_admitted=3), "scheduler totals"),
        (_without(wire, exercised_reference_count=1), "reference evidence"),
        (
            _without(wire, after_gpu={**wire["after_gpu"], "memory_used_mib": 4096}),
            "did not return",
        ),
        # R2 P4a T2: both callers send the same source, so they count the same frames.
        (
            _without(
                wire,
                candidates=[wire["candidates"][0], _shifted(wire["candidates"][1], 1)],
            ),
            "position budgets are inconsistent",
        ),
    )
    for changed, message in wire_cases:
        with pytest.raises(ValueError, match=message):
            q.Qwen21HttpReport.model_validate(changed)

    def with_reference(extra_frames: int) -> dict[str, Any]:
        reference_case = {
            **_shifted(candidate, extra_frames),
            "request_id": q.HTTP_REFERENCE_ID,
            "output_file": f"candidate-{q.HTTP_REFERENCE_ID}.png",
            "provenance_file": f"provenance-{q.HTTP_REFERENCE_ID}.json",
            "reference_sha256s": ["d" * 64],
        }
        reference_case["position_budget"]["condition_count"] = 2
        return _without(
            wire,
            reference_case=reference_case,
            exercised_reference_count=1,
            scheduler_admitted=3,
            scheduler_completed=3,
        )

    # The reference case must count more frames than the same source alone.
    q.Qwen21HttpReport.model_validate(with_reference(16))
    for extra_frames in (0, -1):
        with pytest.raises(ValueError, match="position budgets are inconsistent"):
            q.Qwen21HttpReport.model_validate(with_reference(extra_frames))
    with pytest.raises(ValueError, match="identity is inconsistent"):
        q.Qwen21HttpCandidate.model_validate(
            {**candidate, "output_file": "candidate-qwen-http-x.png"}
        )

    # A foreign flag in the report (for example eligibility) is stale evidence.
    flipped = _without(wire, evaluation_only=True, production_eligible=False)
    http_path.write_text(json.dumps(flipped), encoding="utf-8")
    route["http_evidence_sha256"] = _sha(http_path)
    served = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    with pytest.raises(q.Qwen21QualificationError, match="HTTP evidence is invalid"):
        q.validate_qwen21_http_report(served, binding)


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_http_runner_records_a_server_that_exits_before_readiness(
    project_root: Path,
    project_tmp: Path,
    run_dir: str,
    qwen_resolved: Any,
    fakes: list[FakeAdapter],
    monkeypatch: pytest.MonkeyPatch,
    linux_guardian_setup_failure,
    platform: str,
) -> None:
    _payload, bound, _base_path, _service_path = _bound_qwen_route(
        project_root, project_tmp, run_dir, qwen_resolved, monkeypatch, http_output="failed"
    )
    binding = q.load_qwen21_route_binding(bound, "qwen-image")
    jobs = _fake_http_boundary(
        monkeypatch, project_tmp, bound, binding, _FakeServedProcess(exit_code=3)
    )
    spawn_arguments: dict[str, Any] = {}
    if platform == "linux":
        qualification = bound.settings.editor.services["qwen-image"].http_qualification
        route = bound.settings.editor.services["qwen-image"]
        bound.settings.editor.services["qwen-image"] = route.model_copy(
            update={
                "http_qualification": type(qualification).model_validate(
                    {
                        **qualification.model_dump(),
                        "startup_timeout_seconds": 6.7,
                        "teardown_timeout_seconds": 0.94,
                    }
                )
            }
        )
        process = _FakeServedProcess(exit_code=3)
        process.cleanup_verified = True
        monkeypatch.setattr(q, "sys", SimpleNamespace(platform="linux"))
        monkeypatch.setattr(q, "check_linux_ownership_setup", lambda *_a: None)
        monkeypatch.setattr(q, "LinuxOwnedProcess", _FakeServedProcess)

        def linux_spawn(**kwargs):
            spawn_arguments.update(kwargs)
            return process

        monkeypatch.setattr(_FakeServedProcess, "spawn", linux_spawn, raising=False)
    arguments: dict[str, Any] = {
        "config_path": Path("configs/dev.yaml"),
        "route_id": "qwen-image",
        "prompt": "Paint the mug cobalt blue.",
        "reference_prompt": None,
        "seed_a": 1,
        "seed_b": 2,
    }
    with pytest.raises(q.Qwen21QualificationError, match="HTTP qualification failed"):
        q.run_qwen21_http_qualification(bound, **arguments)
    failure = json.loads(
        (project_root / run_dir / "failed" / q.HTTP_FAILURE).read_text(encoding="utf-8")
    )
    assert failure["error_reason"] == "Qwen HTTP server exited before readiness"
    assert failure["process_reaped"] is True and failure["resource_returned"] is True
    if platform == "linux":
        assert not jobs
        assert spawn_arguments["startup_timeout_seconds"] == 6.7
        assert spawn_arguments["shutdown_seconds"] == pytest.approx(0.47)
        assert spawn_arguments["kill_seconds"] == pytest.approx(0.47)
        # The served editor's lease-holding compute guardians deposit with this root.
        assert spawn_arguments["lease_custody"] is True
        assert "inherit_fds" not in spawn_arguments
    else:
        assert jobs[0].closed
    assert not (project_root / run_dir / "failed" / q.HTTP_REPORT).exists()
    with pytest.raises(q.Qwen21QualificationError, match="prompt or seeds"):
        q.run_qwen21_http_qualification(bound, **{**arguments, "seed_a": -1})
    monkeypatch.setattr(q, "sys", SimpleNamespace(platform="linux"))
    from image_correction.sam3_process_ownership import ProcessOwnershipError

    monkeypatch.setattr(q, "project_editor_python", lambda _root: Path(sys.executable))
    linux_guardian_setup_failure()
    from image_correction.linux_process_ownership import LinuxOwnedProcess

    monkeypatch.setattr(q, "LinuxOwnedProcess", LinuxOwnedProcess)
    from image_correction.linux_process_ownership import check_linux_ownership_setup

    monkeypatch.setattr(q, "check_linux_ownership_setup", check_linux_ownership_setup)
    with pytest.raises(
        ProcessOwnershipError, match="PR_SET/GET_CHILD_SUBREAPER support and permission"
    ):
        q.run_qwen21_http_qualification(bound, **arguments)


@pytest.mark.parametrize(
    "service_update",
    [
        {"tls_mode": "service"},
        {"tls_mode": "proxy"},
        {"inbound_api_key_file": "./.secrets/qwen-image-inbound.api-key"},
    ],
)
def test_http_runner_preflight_refuses_a_tls_or_keyed_listener_without_gpu(
    project_root: Path, monkeypatch: pytest.MonkeyPatch, service_update: dict[str, str]
) -> None:
    """QA round 2 item 8: the plain loopback harness refuses before any process starts."""

    resolved = load_runtime_settings("configs/qwen-image-2-1.example.yaml", project_root)
    monkeypatch.setattr(q, "load_qwen21_route_binding", lambda *_args: object())
    local = resolved.settings.editor.local_for_route("qwen-image")
    assert local is not None and local.service is not None
    assert local.service.tls.mode == "none" and local.service.inbound_api_key_file is None
    updates: dict[str, object] = {}
    if "tls_mode" in service_update:
        updates["tls"] = local.service.tls.model_copy(update={"mode": service_update["tls_mode"]})
    if "inbound_api_key_file" in service_update:
        updates["inbound_api_key_file"] = service_update["inbound_api_key_file"]
    # model_copy skips validation: only the harness preflight is under test here.
    changed = local.model_copy(update={"service": local.service.model_copy(update=updates)})
    editor = resolved.settings.editor
    selection = (
        {"local_services": {**editor.local_services, "qwen-image": changed}}
        if "qwen-image" in editor.local_services
        else {"local": changed}
    )
    settings = resolved.settings.model_copy(update={"editor": editor.model_copy(update=selection)})
    with pytest.raises(
        q.Qwen21QualificationError, match="plaintext listener without an inbound key"
    ):
        q._run_http_qualification(
            SimpleNamespace(settings=settings),  # type: ignore[arg-type]
            config_path=Path("configs/qwen-image-2-1.example.yaml"),
            route_id="qwen-image",
            prompt="Paint the mug cobalt blue.",
            reference_prompt=None,
            seed_a=1,
            seed_b=2,
        )


def test_the_qwen_capacity_digest_is_of_the_served_capacity_wire(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3-QUAL-SIGNALS: the digest binds ``editor_capacity_wire``, which omits ``warm``."""

    from test_images_edit_signals_projection import served_service_configs

    from image_correction.editor_service import editor_capacity_wire

    plain, warm = served_service_configs()
    assert warm.warm is not None
    binding = SimpleNamespace(capabilities=object())
    monkeypatch.setattr(q, "_route_resolved", lambda *_a: object())
    monkeypatch.setattr(q, "_client_config", lambda *_a: replace(plain))
    digests = []
    for config in (plain, warm):
        monkeypatch.setattr(
            q, "editor_service_config_from_settings", lambda *_a, _c=config, **_k: _c
        )
        digest = q._wire_config_digests(object(), binding, object())  # type: ignore[arg-type]
        digests.append(digest[0])
    served = q._json_sha256(editor_capacity_wire(plain))
    assert digests == [served, served]


def test_the_qwen_capacity_digest_equals_the_hash_of_what_the_real_app_serves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3-QUAL-SIGNALS: served ``capacity`` of the real editor app, with and without ``warm``."""

    from test_images_edit_signals_projection import (
        served_capacity_and_config,
        served_service_configs,
    )

    served, config = served_capacity_and_config()
    warm = served_service_configs()[1].warm
    assert warm is not None and "warm" not in served
    binding = SimpleNamespace(capabilities=object())
    monkeypatch.setattr(q, "_route_resolved", lambda *_a: object())
    monkeypatch.setattr(q, "_client_config", lambda *_a: replace(config))
    for variant in (config, replace(config, warm=warm)):
        monkeypatch.setattr(
            q, "editor_service_config_from_settings", lambda *_a, _c=variant, **_k: _c
        )
        digest = q._wire_config_digests(object(), binding, object())[0]  # type: ignore[arg-type]
        assert digest == q._json_sha256(served)
