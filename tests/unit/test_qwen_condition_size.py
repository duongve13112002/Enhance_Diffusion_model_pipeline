"""R3-QCS attack regressions; all compute/provider boundaries are labelled doubles."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import importlib.util
import inspect
import io
import json
import math
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from test_images_edit_endpoint import (
    _form,
    _post,
    _qwen_capabilities,
    _service,
)
from test_qwen21_editor import (
    FakeTensor,
    FakeTokenizer,
    QwenPipeline,
    backend,
    fake_torch,
    png_bytes,
    qwen_config,
)
from test_qwen21_editor import (
    request as default_request,
)

import image_correction
import image_correction.qwen21_qualification as qualification
import image_correction.qwen_condition_size as sizing
from image_correction.config import (
    GeminiEditorSettings,
    LocalEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import EditorResult, EditorResultStatus, EditRequest
from image_correction.editor_process import EditorProcessAdapter, EditorProcessConfig
from image_correction.editor_service import create_editor_app
from image_correction.editor_worker_protocol import (
    EditorWorkerProtocolError,
    encode_frame,
    parse_results,
    read_frame,
    result_payload,
)
from image_correction.images_edit_endpoint import images_edit_response
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.openai_images_editor import (
    AsyncOpenAIImagesEditorAdapter,
    _OpenAIImagesValidationCore,
)
from image_correction.paths import ProjectPaths
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.prompt_contract import PromptContract
from image_correction.qwen_condition_diagnostic import (
    QwenDiagnosticProcess,
    diagnostic_inference,
)
from image_correction.qwen_condition_size import (
    QwenGeometryObservation,
    QwenSizingError,
    QwenSizingPlan,
    build_sizing_plan,
    condition_dimensions,
    exact_condition_scalar,
    observe_condition_geometry,
)
from image_correction.qwen_prompt_contract import require_supported_qwen_prompt_mapping
from image_correction.qwen_prompt_tokens import (
    QwenPromptCounter,
    QwenPromptError,
    prompt_sizing_plan,
)
from tests.config_factories import gguf_package_identity, make_editor_external_client_config

ROOT = Path(__file__).resolve().parents[2]
assert (
    Path(image_correction.__file__)
    .resolve()
    .is_relative_to(Path(os.environ.get("QWEN_EXPECTED_SOURCE_ROOT", str(ROOT / "src"))).resolve())
)


def plan(
    policy: str = "match_output",
    sizes: tuple[tuple[int, int], ...] = ((1536, 1024),),
    **overrides: Any,
) -> QwenSizingPlan:
    return build_sizing_plan(
        policy,
        1024,
        sizes,
        max_side=overrides.get("max_side", 2048),
        max_pixels=overrides.get("max_pixels", 2048**2),
        max_reference_pixels=overrides.get("max_reference_pixels", 2048**2),
        diagnostic=overrides.get("diagnostic", False),
    )


def contract(policy: str, resolution: int = 1024, tokens: int = 8192) -> PromptContract:
    payload = _qwen_capabilities().prompt_contract.model_dump()
    payload.update(
        condition_size_policy=policy, condition_resolution=resolution, max_prompt_tokens=tokens
    )
    return PromptContract.model_validate(payload)


def request(
    policy: str, size: tuple[int, int] = (1536, 1024), references: tuple[bytes, ...] = ()
) -> EditRequest:
    from tests.config_factories import gguf_package_identity

    caps = qualification._base_capabilities(
        gguf_package_identity("qwen_image_2_1"),
        "a" * 64,
        len(references),
        bool(references),
        contract(policy),
        reference_manifest_required=True,
    )
    return qualification.qwen21_request(
        "qwen-condition-test",
        png_bytes(*size, (1, 2, 3)),
        ImageSize(width=size[0], height=size[1]),
        caps,
        prompt="Paint the mug blue.",
        seed=17,
        references=references,
    )


class ObservingPipeline(QwenPipeline):
    """Labelled double of the inspected vision-keyword/VAE-positional calls."""

    def __init__(self, *, mismatch: bool = False, omit: bool = False) -> None:
        super().__init__()
        self.mismatch, self.omit = mismatch, omit

    def encode_prompt(self, image: Any = None, **kwargs: Any) -> Any:
        return FakeTensor()

    def prepare_latents(self, images: Any = None, *args: Any, **kwargs: Any) -> Any:
        return FakeTensor()

    def __call__(self, **kwargs: Any) -> SimpleNamespace:
        if self.raise_error is not None:
            raise self.raise_error
        sizes = [
            condition_dimensions(kwargs["output_resolution"], *i.size) for i in kwargs["image"]
        ]
        if self.mismatch:
            sizes[0] = (256, 256)
        if not self.omit:
            self.encode_prompt(image=[Image.new("RGB", size) for size in sizes])
            self.prepare_latents(
                [SimpleNamespace(shape=(1, 4, 1, h, w)) for w, h in sizes],
                1,
                4,
                kwargs["height"],
                kwargs["width"],
                "bfloat16",
                "cuda",
                kwargs["generator"],
            )
        self.calls.append(kwargs)
        return SimpleNamespace(
            images=[
                Image.new("RGBA", (kwargs["width"], kwargs["height"])) for _ in kwargs["prompt"]
            ]
        )


ObservingPipeline.__call__.__signature__ = inspect.signature(QwenPipeline.__call__)


def configured_backend(tmp_path: Path, policy: str, **changes: Any) -> tuple[Any, Any, list[int]]:
    config = qwen_config(
        tmp_path,
        condition_size_policy=policy,
        condition_resolution=1024,
        source_min_side=256,
        source_max_side=2048,
        source_max_pixels=2048**2,
        max_total_reference_pixels=2048**2,
        max_prompt_tokens=8192,
        **changes,
    )
    return backend(config, ObservingPipeline())


def observation(sizing_plan: QwenSizingPlan) -> QwenGeometryObservation:
    return QwenGeometryObservation(
        observation_revision=sizing.OBSERVATION_REVISION,
        plan=sizing_plan,
        plan_digest=sizing_plan.digest,
        condition_vlm_sizes=sizing_plan.expected_condition_sizes,
        condition_vae_sizes=sizing_plan.expected_condition_sizes,
        actual_output_size=sizing_plan.requested_output_size,
        size_mismatch_action="none",
    )


def test_atk_bind_01_sizing_plan_digest_differs_across_policies_with_same_input_size() -> None:
    assert plan().digest != plan("runtime_default").digest
    with pytest.raises(ValidationError):
        plan().effective_condition_resolution = 1024


def test_atk_bind_02_cross_binding_policy_disagreement_fails_config_validation() -> None:
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "qwen-image"
    ]
    payload = local.model_dump(mode="python")
    payload["qwen_image"]["condition_size_policy"] = "match_output"
    with pytest.raises(ValidationError, match="differs from backend"):
        LocalEditorSettings.model_validate(payload)
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    settings["editor"]["openai_images_routes"]["qwen-image-images-edit"]["prompt_contract"][
        "condition_size_policy"
    ] = "match_output"
    with pytest.raises(ValidationError, match="differs from its managed listener"):
        RuntimeSettings.model_validate(settings)


def test_atk_bind_03_stale_policy_evidence_fails_qualification_for_different_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    local = resolved.settings.editor.local_services["qwen-image"]
    payload = local.model_dump(mode="python")
    for key in ("qwen_image", "prompt_contract"):
        payload[key]["condition_size_policy"] = "match_output"
    monkeypatch.setattr(
        qualification, "_qwen_local", lambda _: LocalEditorSettings.model_validate(payload)
    )
    monkeypatch.setattr(qualification, "_run_file", lambda *_: ROOT / "runs/report.json")
    monkeypatch.setattr(
        qualification,
        "_read_model",
        lambda *_: SimpleNamespace(
            condition_size_policy=None,
            qualification=qualification.qualification_from_runtime(resolved),
        ),
    )
    with pytest.raises(
        qualification.Qwen21QualificationError, match="Qwen evidence policy mismatch"
    ):
        qualification.validate_qwen21_qualification_report(resolved, "runs/report.json")


@pytest.mark.parametrize(
    "field", ["observation_revision", "condition_vlm_sizes", "condition_vae_sizes"]
)
def test_atk_bind_04_unversioned_or_missing_observation_evidence_fails_validation(
    field: str,
) -> None:
    raw = observation(plan()).model_dump()
    raw.pop(field)
    with pytest.raises(ValidationError):
        QwenGeometryObservation.model_validate(raw)
    raw["observation_revision"] = "obsolete-v0"
    with pytest.raises(ValidationError):
        QwenGeometryObservation.model_validate(raw)


def test_atk_geom_01_match_output_scalar_search_strictly_32_aligned() -> None:
    assert exact_condition_scalar(1536, 1024) == 1248


def test_atk_geom_02_match_output_refuses_when_no_exact_scalar_exists() -> None:
    with pytest.raises(QwenSizingError, match="no_exact_condition_scalar"):
        plan(sizes=((256, 448),))


def test_atk_geom_03_scalar_search_tie_breaks_to_lower_scalar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        sizing, "condition_dimensions", lambda r, w, h: (w, h) if r in (256, 288) else (0, 0)
    )
    assert exact_condition_scalar(272, 272) == 256


@pytest.mark.parametrize("size", [(1024, 1024), (256, 2048), (2048, 256)])
def test_atk_geom_04_exact_scalar_search_portrait_landscape_square_symmetry(
    size: tuple[int, int],
) -> None:
    try:
        scalar = exact_condition_scalar(*size)
    except QwenSizingError:
        with pytest.raises(QwenSizingError, match="no_exact_condition_scalar"):
            exact_condition_scalar(*reversed(size))
        return
    assert exact_condition_scalar(*reversed(size)) == scalar
    assert condition_dimensions(scalar, *size) == size


def test_atk_geom_05_match_output_rejects_reference_exceeding_max_side_after_scaling(
    tmp_path: Path,
) -> None:
    core, _, loads = configured_backend(
        tmp_path,
        "match_output",
        reference_evaluation_enabled=True,
        reference_hard_limit=1,
        reference_soft_limit=1,
    )
    req = request("match_output", references=(png_bytes(2048, 256, (2, 3, 4)),))
    with pytest.raises(LocalEditorError, match="Qwen sizing") as failure:
        core.edit_batch((EditorWorkItem(req),))
    assert failure.value.code == "reference_geometry_exceeded" and loads == []


def test_atk_geom_06_prompt_preflight_uses_effective_resolution_for_rope_budget() -> None:
    sizes = ((1536, 1024), (512, 512))
    default = QwenPromptCounter(FakeTokenizer(), contract("runtime_default"))
    probe = default.check(
        "word", condition_sizes=sizes, target_size=sizes[0], max_prompt_characters=65536
    )
    prompt = "word " * (8192 - probe.condition_frames - probe.text_tokens)
    assert default.check(
        prompt, condition_sizes=sizes, target_size=sizes[0], max_prompt_characters=65536
    ).within_limit
    counter = QwenPromptCounter(FakeTokenizer(), contract("match_output"))
    with pytest.raises(QwenPromptError, match="position budget"):
        counter.check(
            prompt,
            condition_sizes=sizes,
            target_size=sizes[0],
            max_prompt_characters=65536,
            sizing_plan=plan(sizes=sizes),
        )
    with pytest.raises(QwenPromptError, match="plan is required"):
        counter.check(
            "word", condition_sizes=sizes, target_size=sizes[0], max_prompt_characters=65536
        )


def test_atk_geom_07_match_output_enforces_scaled_reference_pixel_budget() -> None:
    with pytest.raises(QwenSizingError, match="reference_pixel_budget_exceeded"):
        plan(sizes=((1536, 1024), (256, 256), (256, 256)), max_reference_pixels=2_000_000)


def test_a_none_geometry_bound_is_left_to_the_route_and_a_given_bound_still_refuses() -> None:
    """R3-CEILING-SWEEP: the production sizing plan carries no source constant as a bound."""

    sizes = ((1536, 1024), (256, 256), (256, 256))
    unbounded = plan(sizes=sizes, max_side=None, max_pixels=None, max_reference_pixels=None)
    assert unbounded.requested_output_size == (1536, 1024)
    with pytest.raises(QwenSizingError, match="condition_geometry_exceeded"):
        plan(sizes=sizes, max_side=1024, max_pixels=None, max_reference_pixels=None)
    with pytest.raises(QwenSizingError, match="condition_geometry_exceeded"):
        plan(sizes=sizes, max_side=None, max_pixels=1_000_000, max_reference_pixels=None)
    with pytest.raises(QwenSizingError, match="reference_pixel_budget_exceeded"):
        plan(sizes=sizes, max_side=None, max_pixels=None, max_reference_pixels=2_000_000)


@pytest.mark.asyncio
async def test_atk_proto_01_images_edit_endpoint_refuses_match_condition() -> None:
    record = {"batches": [], "lock": threading.Lock()}
    caps = _qwen_capabilities().model_copy(update={"prompt_contract": contract("match_condition")})
    service = _service(record, caps, references=2)
    app = create_editor_app(
        service,
        authorization_value="test-only-qcs-key",
        images_edit=SimpleNamespace(mask_encoding="none", extension_fields=()),
    )
    try:
        data, files = _form(fields={"model": caps.model_id}, mask=None)
        response = await _post(
            app, data, files, headers={"Authorization": "Bearer test-only-qcs-key"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "condition_output_size_mismatch"
        assert record["batches"] == []
    finally:
        service.close()


@pytest.mark.parametrize("rotated", [False, True])
def test_atk_proto_02_response_extension_plan_digest_mismatch_rejected(
    tmp_path: Path, rotated: bool
) -> None:
    from test_editor_client import rotated_request

    from image_correction.editor_source_media import orient_edit_source

    core, _, _ = configured_backend(tmp_path, "match_output")
    req = request("match_output")
    if rotated:
        req = rotated_request(req)
    result = core.edit_batch((EditorWorkItem(req),))[0]
    wire = images_edit_response(result, req, max_output_bytes=1_000_000)
    parser = _OpenAIImagesValidationCore()
    parser._config = SimpleNamespace(
        max_response_bytes=2_000_000,
        max_candidate_bytes=1_000_000,
        max_output_pixels=2048**2,
        output_format="png",
        prompt_contract=contract("match_output"),
    )
    orientation = orient_edit_source(req.source.data, "preserve_bytes", max_image_pixels=2048**2)
    media = {
        "output_size": req.source.descriptor.size,
        "source_orientation": orientation.record,
        "reference_transfers": (),
    }
    assert parser._parse_response(req, wire, **media).status is EditorResultStatus.COMPLETED
    from openai.types import ImagesResponse

    sdk_response = ImagesResponse.model_validate(wire)
    assert parser._parse_response(req, sdk_response, **media).status is EditorResultStatus.COMPLETED
    wire["x_qwen_geometry_record"]["geometry"]["plan_digest"] = "0" * 64
    rejected = parser._parse_response(req, wire, **media)
    assert rejected.reason_codes == ("geometry_record_digest_mismatch",)


@pytest.mark.parametrize("runtime", ["sglang:f9c2791460b3", "vllm-omni:unqualified"])
def test_atk_proto_03_external_routes_refuse_condition_size_policy(runtime: str) -> None:
    with pytest.raises(ValueError, match="condition_size_policy_unqualified"):
        require_supported_qwen_prompt_mapping("qwen-image-2.1", runtime, "match_output")
    adapter = SimpleNamespace(
        _config=SimpleNamespace(
            capability_evidence=None,
            reference_transfer=None,
            prompt_contract=contract("match_output"),
            runtime_revision=runtime,
            runtime_id="sglang-diffusion",
            provider_id="self-hosted-sglang-diffusion",
        )
    )
    req = request("match_output")
    assert (
        AsyncOpenAIImagesEditorAdapter._prepare_request(adapter, req, compile_edit_instruction(req))
        == "condition_size_policy_unqualified"
    )


def test_atk_proto_04_config_and_plan_digests_platform_invariant(tmp_path: Path) -> None:
    assert PureWindowsPath("models/qwen/a").as_posix() == PurePosixPath("models/qwen/a").as_posix()
    assert (
        plan().digest
        == hashlib.sha256(
            json.dumps(plan().model_dump(), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    raw = plan().model_dump_json()
    assert QwenSizingPlan.model_validate_json(raw).digest == plan().digest
    config = qwen_config(tmp_path)
    digests = []
    for root in (PureWindowsPath("C:/project"), PurePosixPath("/project")):
        clone = object.__new__(type(config))
        for key, value in asdict(config).items():
            if isinstance(value, Path):
                value = (
                    root
                    if key == "project_root"
                    else root / value.relative_to(config.project_root).as_posix()
                )
            object.__setattr__(clone, key, value)
        process = process_config(config)
        object.__setattr__(process, "project_root", root)
        digests.append(qualification._base_config_sha256(clone, process))
    assert digests[0] == digests[1]


def comparison_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "qcs_compare", ROOT / "scripts/qwen21_condition_size_compare.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def comparison_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, fail_cleanup: bool = False
) -> tuple[Any, argparse.Namespace, list[Any]]:
    module = comparison_module()
    original = load_runtime_settings("configs/dev.yaml", ROOT)
    resolved = SimpleNamespace(
        settings=original.settings,
        project_paths=ProjectPaths(tmp_path),
        config_path=ROOT / "configs/dev.yaml",
    )
    source = tmp_path / "runs/source.png"
    source.parent.mkdir()
    source.write_bytes(png_bytes(1536, 1024, (1, 2, 3)))
    (source.parent / "prompt.txt").write_text("Paint the mug blue.", encoding="utf-8")
    arguments = argparse.Namespace(
        project_root=str(tmp_path),
        config="configs/dev.yaml",
        route_id="qwen-image",
        source="runs/source.png",
        prompt_file="runs/prompt.txt",
        seed=19,
        output_directory="runs/comparison",
        sample_interval_seconds=0.037,
    )
    cores: list[Any] = []
    monkeypatch.setattr(module, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(
        module,
        "_route_resolved",
        lambda _, local: SimpleNamespace(
            project_paths=resolved.project_paths,
            settings=SimpleNamespace(editor=SimpleNamespace(local=local)),
        ),
    )
    monkeypatch.setattr(module, "qualification_environment", lambda _: nullcontext())
    monkeypatch.setattr(module, "editor_resource_envelope_from_settings", lambda _: object())
    monkeypatch.setattr(
        module,
        "_backend_config",
        lambda root, paths, local, envelope: qwen_config(
            root,
            condition_size_policy=local.qwen_image.condition_size_policy,
            condition_resolution=1024,
            source_min_side=256,
            source_max_side=2048,
            source_max_pixels=2048**2,
            max_total_reference_pixels=2048**2,
            max_prompt_tokens=local.prompt_contract.max_prompt_tokens,
        ),
    )
    monkeypatch.setattr(module, "_process_config", lambda root, cfg, *_: process_config(cfg))
    monkeypatch.setattr(
        module,
        "_package_identity",
        lambda *_: gguf_package_identity("qwen_image_2_1"),
    )
    monkeypatch.setattr(
        module,
        "_prove_closure",
        lambda _: SimpleNamespace(model_dump=lambda **_: {"label": "mock_contract"}),
    )
    monkeypatch.setattr(module, "_files_sha256", lambda _: {"double": "f" * 64})
    # The private-eval runtime distribution is not installed in the CPU CI environment;
    # the report only records its version, so a labelled double version stands in for it.
    real_version = importlib.metadata.version
    monkeypatch.setattr(
        module.importlib.metadata,
        "version",
        lambda name: "0.0.0+test-double" if name == "weellm" else real_version(name),
    )
    monkeypatch.setattr(
        module,
        "_required_gpu_sample",
        lambda _gpu_id, _misses: SimpleNamespace(
            model_dump=lambda **_: {"label": "mock_contract", "used": 0}
        ),
    )

    def gpu_return(*_args: Any, qualification: Any, misses: Any) -> Any:
        assert qualification is resolved.settings.qualification
        return module._required_gpu_sample(0, misses)

    def resources_returned(*_args: Any, qualification: Any) -> bool:
        assert qualification is resolved.settings.qualification
        return True

    monkeypatch.setattr(module, "_await_gpu_return", gpu_return)
    monkeypatch.setattr(module, "_resources_returned", resources_returned)
    monkeypatch.setattr(module, "_listeners", lambda: [])
    monkeypatch.setattr(module, "_board_state", lambda _: "labelled board process double")

    class ProcessDouble:
        def __init__(self, config: Any) -> None:
            self._admission, _, _ = backend(config.backend, ObservingPipeline())
            self.config = config
            self.closed = False
            self.running = False
            self.end_to_end_timeout_seconds = 3.0
            self.pid = 100 + len(cores)
            cores.append(self)

        def _validate_batch(self, items: Any) -> None:
            from image_correction.qwen_condition_diagnostic import diagnostic_preflight

            diagnostic_preflight(self._admission, items[0].request)

        def _owned_process_ids(self) -> tuple[int, ...]:
            return (self.pid,) if self.running else ()

        def run(self, req: EditRequest) -> Any:
            assert all(previous.closed for previous in cores[:-1])
            self.running = True
            return diagnostic_inference(self._admission, req)

        def close(self) -> None:
            self.closed = True
            self.running = False
            self._admission.unload()
            # Each real arm is its own process; end this virtual process's owned precision.
            from image_correction import resources

            resources._TF32_OWNER = None
            resources._TF32_STARTED = False

        def snapshot(self) -> Any:
            from image_correction.editor_process import EditorProcessSnapshot

            return EditorProcessSnapshot(
                1,
                1,
                False,
                True,
                not fail_cleanup,
                True,
                "labelled_double",
                None,
                0,
                False,
                False,
                0.1,
                0.2,
            )

    class SamplerDouble:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            assert kwargs["sample_interval_seconds"] == 0.037
            self.probe = args[1]

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def sample_now(self) -> None:
            self.probe()

        def peaks(self) -> tuple[int, int]:
            return 17, 1000

    monkeypatch.setattr(module, "QwenDiagnosticProcess", ProcessDouble)
    monkeypatch.setattr(module, "_ResourceSampler", SamplerDouble)
    return module, arguments, cores


def process_config(cfg: Any) -> EditorProcessConfig:
    return EditorProcessConfig(
        project_root=cfg.project_root,
        backend=cfg,
        max_image_bytes=100_000,
        max_request_body_bytes=200_000,
        max_frame_bytes=8_000_000,
        max_output_bytes=cfg.max_output_bytes,
        max_batch_size=1,
        startup_timeout_seconds=1.0,
        request_timeout_seconds=1.0,
        shutdown_seconds=1.0,
        kill_seconds=1.0,
        memory_poll_seconds=0.2,
        cpu_threads=1,
    )


def test_atk_proto_05_comparison_script_aborts_arm_b_if_arm_a_teardown_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, args, children = comparison_fixture(tmp_path, monkeypatch, fail_cleanup=True)
    report = module.compare(args)
    assert report["arms"]["A"]["status"] == "failed"
    assert report["arms"]["B"]["status"] == "not_run" and len(children) == 1
    assert (tmp_path / "runs/comparison/candidate-A.png").is_file()


def test_atk_conc_01_batch_compatibility_key_isolates_different_sizing_policies(
    tmp_path: Path,
) -> None:
    default, _, _ = configured_backend(tmp_path, "runtime_default")
    aligned, _, _ = configured_backend(tmp_path, "match_output")
    default_req, aligned_req = request("runtime_default"), request("match_output")
    assert default.compatibility_key(default_req) != aligned.compatibility_key(aligned_req)
    with pytest.raises(LocalEditorError):
        aligned.edit_batch((EditorWorkItem(default_req), EditorWorkItem(aligned_req)))


@pytest.mark.parametrize("failure", [RuntimeError, KeyboardInterrupt])
def test_atk_conc_02_observers_unconditionally_restored_on_exception(
    failure: type[BaseException],
) -> None:
    pipeline = ObservingPipeline()
    before = dict(vars(pipeline))
    encode, latents = pipeline.encode_prompt, pipeline.prepare_latents
    with pytest.raises(failure), observe_condition_geometry(pipeline, plan()):
        raise failure()
    assert pipeline.encode_prompt == encode and pipeline.prepare_latents == latents
    assert vars(pipeline) == before


def test_atk_conc_03_comparison_script_runs_separate_subprocesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, args, children = comparison_fixture(tmp_path, monkeypatch)
    report = module.compare(args)
    assert report["status"] == "completed" and len(children) == 2, json.dumps(
        report, sort_keys=True
    )
    assert children[0].pid != children[1].pid and all(child.closed for child in children)
    with Image.open(tmp_path / "runs/comparison/candidate-B.png") as image:
        assert image.size == (1248, 832)
    assert report["seed"] == 19 and report["diagnostic_only"] is True
    assert issubclass(QwenDiagnosticProcess, EditorProcessAdapter)


def test_atk_conc_04_concurrent_requests_do_not_mutate_backend_state(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "match_output")
    requests = [request("match_output", (512, 512)), request("match_output")]
    with ThreadPoolExecutor(max_workers=2) as executor:
        keys = list(executor.map(core.compatibility_key, requests))
    assert [key.effective_condition_resolution for key in keys] == [512, 1248]
    assert not hasattr(core, "_effective_resolution") and not core.loaded


def test_atk_fail_01_no_exact_scalar_fails_before_model_allocation(tmp_path: Path) -> None:
    core, _, loads = configured_backend(tmp_path, "match_output")
    with pytest.raises(LocalEditorError) as failure:
        core.edit_batch((EditorWorkItem(request("match_output", (320, 576))),))
    assert failure.value.code == "no_exact_condition_scalar" and loads == []


def test_atk_fail_02_observed_condition_mismatch_aborts_and_discards_output(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "match_output")
    pipeline = ObservingPipeline(mismatch=True)
    core.pipeline_loader = lambda _: (
        pipeline,
        fake_torch(),
    )
    with pytest.raises(LocalEditorError) as failure:
        core.edit_batch((EditorWorkItem(request("match_output")),))
    assert failure.value.code == "observed_condition_mismatch" and not pipeline.calls
    assert not list(tmp_path.rglob("*.png"))


def test_atk_fail_03_missing_runtime_observations_fails_report_verification() -> None:
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "qwen-image"
    ]
    local = local.model_copy(
        update={
            "qwen_image": local.qwen_image.model_copy(
                update={"condition_size_policy": "match_output"}
            )
        }
    )
    with pytest.raises(
        qualification.Qwen21QualificationError, match="missing_geometry_observations"
    ):
        qualification._require_geometry_observation(None, local, ((1536, 1024),), (1536, 1024))


def test_atk_fail_04_preservation_evaluator_rejects_diagnostic_b_output(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "match_condition")
    result = diagnostic_inference(core, request("match_condition"))
    assert result.geometry.actual_output_size == (1248, 832)
    with pytest.raises(ValueError, match="cannot_evaluate_preservation"):
        qualification.require_qwen_preservation_geometry(
            result.geometry.plan.source_size, result.geometry.actual_output_size
        )
    with pytest.raises(ValidationError):
        EditorResult.model_validate(result.model_dump())
    refusing, _, loads = configured_backend(tmp_path, "match_condition")
    with pytest.raises(LocalEditorError) as error:
        refusing.edit_batch((EditorWorkItem(request("match_condition")),))
    assert error.value.code == "condition_output_size_mismatch" and not loads


def test_atk_cfg_01_condition_size_policy_omission_parity(tmp_path: Path) -> None:
    omitted = qwen_config(tmp_path)
    explicit = replace(omitted, condition_size_policy="runtime_default")
    assert asdict(omitted) == asdict(explicit)
    assert qualification._base_config_sha256(
        omitted, process_config(omitted)
    ) == qualification._base_config_sha256(explicit, process_config(explicit))
    assert "condition_size_policy" not in contract("runtime_default").model_dump()
    assert (
        "qwen_geometry"
        not in backend(omitted)[0]
        .edit_batch((EditorWorkItem(default_request("default-parity")),))[0]
        .provenance.model_dump()
    )


@pytest.mark.parametrize(
    "policy", ["MATCH_OUTPUT", "match-output", None, 123, True, "custom_policy"]
)
def test_atk_cfg_02_invalid_condition_size_policy_rejected(policy: Any) -> None:
    payload = contract("runtime_default").model_dump()
    payload["condition_size_policy"] = policy
    with pytest.raises(ValidationError):
        PromptContract.model_validate(payload)
    from image_correction.config import QwenImageRouteSettings

    payload = (
        load_runtime_settings("configs/dev.yaml", ROOT)
        .settings.editor.local_services["qwen-image"]
        .qwen_image.model_dump()
    )
    payload["condition_size_policy"] = policy
    with pytest.raises(ValidationError):
        QwenImageRouteSettings.model_validate(payload)


def test_atk_cfg_03_non_qwen_routes_forbid_condition_size_policy() -> None:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.gemini.model_dump()
    payload["condition_size_policy"] = "match_output"
    with pytest.raises(ValidationError, match="Extra inputs"):
        GeminiEditorSettings.model_validate(payload)
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local.model_dump(
        mode="python"
    )
    local["condition_size_policy"] = "match_output"
    with pytest.raises(ValidationError, match="Extra inputs"):
        LocalEditorSettings.model_validate(local)


@pytest.mark.parametrize("policy", ["runtime_default", "match_output", "match_condition"])
@pytest.mark.parametrize("resolution", [1000, 128, True])
def test_atk_cfg_04_invalid_condition_resolution_fails_under_all_policies(
    policy: str, resolution: int
) -> None:
    with pytest.raises(ValidationError):
        contract(policy, resolution)


@pytest.mark.parametrize("policy", ["runtime_default", "match_output", "match_condition"])
def test_condition_resolution_above_the_former_2048_ceiling_is_a_profile_value(
    policy: str,
) -> None:
    assert contract(policy, 2080).condition_resolution == 2080


@given(st.integers(8, 64), st.integers(8, 64))
def test_exact_scalar_search_property_is_sound_and_complete(width: int, height: int) -> None:
    size = width * 32, height * 32
    candidates = [r for r in range(256, 2049, 32) if condition_dimensions(r, *size) == size]
    if candidates:
        scalar = exact_condition_scalar(*size)
        assert scalar in candidates
        assert scalar == min(candidates, key=lambda r: (abs(r - (size[0] * size[1]) ** 0.5), r))
    else:
        with pytest.raises(QwenSizingError, match="no_exact_condition_scalar"):
            exact_condition_scalar(*size)


@given(st.integers(8, 64), st.integers(8, 64), st.integers(8, 64), st.integers(65536, 4_194_304))
def test_scaled_reference_bounds_property_never_admits_over_budget(
    source: int, rw: int, rh: int, budget: int
) -> None:
    sizes = ((source * 32, source * 32), (rw * 32, rh * 32))
    expected = tuple(condition_dimensions(source * 32, *s) for s in sizes)
    invalid = (
        any(max(s) > 2048 or s[0] * s[1] > 2048**2 for s in expected)
        or max(sizes[1][0] * sizes[1][1], expected[1][0] * expected[1][1]) > budget
    )
    if invalid:
        with pytest.raises(QwenSizingError):
            plan(sizes=sizes, max_reference_pixels=budget)
    else:
        assert plan(sizes=sizes, max_reference_pixels=budget).expected_condition_sizes == expected


@pytest.mark.parametrize("interval", ["0", "-1", "nan", "inf"])
def test_sampling_interval_invalid_values_refuse(interval: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        comparison_module().positive_interval(interval)


def test_scalar_lookup_cli_refuses_unrepresentable_rectangle(
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = comparison_module()
    assert module.main(["--preflight-size", "320", "576"]) == 2
    assert "no_exact_condition_scalar" in capsys.readouterr().out
    assert module.main(["--preflight-size", "1536", "1024"]) == 0


@lru_cache(maxsize=1)
def installed_calculate_dimensions() -> Any:
    try:
        distribution = importlib.metadata.distribution("diffusers")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("optional pinned Diffusers source is unavailable")
    path = distribution.locate_file("diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py")
    if not path.is_file():
        pytest.skip("optional pinned QwenImage21 source is unavailable")
    parsed = ast.parse(path.read_text(encoding="utf-8"))
    definition = next(
        node
        for node in parsed.body
        if isinstance(node, ast.FunctionDef) and node.name == "calculate_dimensions"
    )
    namespace = {"math": math}
    exec(compile(ast.Module(body=[definition], type_ignores=[]), str(path), "exec"), namespace)
    return namespace["calculate_dimensions"]


@given(st.integers(8, 64), st.integers(8, 64), st.integers(8, 64))
def test_condition_dimensions_matches_installed_source_property(
    resolution: int, width: int, height: int
) -> None:
    expected = installed_calculate_dimensions()((resolution * 32) ** 2, width / height)
    assert condition_dimensions(resolution * 32, width * 32, height * 32) == expected[:2]


def test_nondefault_configured_resolution_and_dynamic_override(tmp_path: Path) -> None:
    core, pipeline, _ = configured_backend(tmp_path, "match_output")
    core.config = replace(core.config, condition_resolution=512)
    req = request("match_output")
    req = req.model_copy(
        update={
            "capabilities": req.capabilities.model_copy(
                update={"prompt_contract": contract("match_output", 512)}
            )
        }
    )
    result = core.edit_batch((EditorWorkItem(req),))[0]
    assert pipeline.calls[0]["output_resolution"] == 1248
    assert result.provenance.qwen_geometry.plan.configured_condition_resolution == 512
    diagnostic = build_sizing_plan(
        "match_condition",
        512,
        ((1536, 1024),),
        max_side=2048,
        max_pixels=2048**2,
        max_reference_pixels=1,
        diagnostic=True,
    )
    assert diagnostic.requested_output_size == condition_dimensions(512, 1536, 1024)


def test_missing_hooks_abort_before_candidate_is_returned(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "match_output")
    pipeline = ObservingPipeline(omit=True)
    core.pipeline_loader = lambda _: (pipeline, fake_torch())
    with pytest.raises(LocalEditorError) as error:
        core.edit_batch((EditorWorkItem(request("match_output")),))
    assert error.value.code == "missing_geometry_observations"


def test_parent_worker_parser_binds_observations_to_exact_request(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "match_output")
    req = request("match_output")
    result = core.edit_batch((EditorWorkItem(req),))[0]
    parent = object.__new__(EditorProcessAdapter)
    parent._generation = 1
    parent.config = process_config(core.config)
    parent._admission = core
    assert parent._decode_generation_result(result_payload((result,), 1), (req,))[0] == result
    foreign = result.model_copy(
        update={"provenance": result.provenance.model_copy(update={"source_sha256": "0" * 64})}
    )
    with pytest.raises(EditorWorkerProtocolError, match="geometry_record_digest_mismatch"):
        parent._decode_generation_result(result_payload((foreign,), 1), (req,))
    absent = result.model_copy(
        update={"provenance": result.provenance.model_copy(update={"qwen_geometry": None})}
    )
    with pytest.raises(EditorWorkerProtocolError, match="missing_geometry_observations"):
        parent._decode_generation_result(result_payload((absent,), 1), (req,))


@pytest.mark.parametrize("references", [(), (png_bytes(512, 768, (4, 5, 6)),)])
def test_a_result_crosses_real_worker_frame_and_parent_decode(
    tmp_path: Path, references: tuple[bytes, ...]
) -> None:
    core, _, _ = configured_backend(tmp_path, "match_output")
    if references:
        core.config = replace(
            core.config,
            reference_evaluation_enabled=True,
            reference_hard_limit=1,
            reference_soft_limit=1,
        )
    req = request("match_output", references=references)
    result = core.edit_batch((EditorWorkItem(req),))[0]
    wire = encode_frame(result_payload((result,), 1), 4_000_000)
    frame = read_frame(io.BytesIO(wire), 4_000_000)
    assert parse_results(frame, 1, (req,), max_output_bytes=1_000_000) == (result,)
    parent = object.__new__(EditorProcessAdapter)
    parent._generation = 1
    parent.config = process_config(core.config)
    parent._admission = core
    assert parent._decode_generation_result(read_frame(io.BytesIO(wire), 4_000_000), (req,)) == (
        result,
    )


def test_a_result_crosses_editor_client_json_body(tmp_path: Path) -> None:
    from image_correction.editor_client import (
        EditorExternalClient,
        MultipartResponse,
    )

    core, _, _ = configured_backend(tmp_path, "match_output")
    req = request("match_output")
    result = core.edit_batch((EditorWorkItem(req),))[0]
    body = json.dumps(result_payload((result,), 1)["results"][0]).encode()

    class Transport:
        """Labelled in-memory multipart boundary; no HTTP request occurs."""

        def post(self, **kwargs: Any) -> MultipartResponse:
            return MultipartResponse(200, "application/json", body)

        def close(self) -> None:
            pass

    cfg = make_editor_external_client_config(
        base_url="https://editor.example.test:443/v1",
        authorization_value="dummy-test-owned",
        timeout_seconds=30.0,
        max_image_bytes=1_000_000,
        max_image_pixels=2048**2,
        max_request_body_bytes=2_000_000,
        max_candidate_bytes=1_000_000,
        max_response_bytes=2_000_000,
        reference_contract_version=req.schema_version,
    )
    with EditorExternalClient(cfg, transport=Transport()) as client:
        received = client.edit(req)

    assert received.provenance is not None
    receipt = received.provenance.source_orientation
    assert receipt is not None
    assert receipt.original_sha256 == receipt.sent_sha256 == req.source.descriptor.sha256
    assert receipt.transform == "none" and receipt.sent_size == (1536, 1024)
    upstream = received.provenance.model_copy(update={"source_orientation": None})
    assert received.model_copy(update={"provenance": upstream}) == result


@pytest.mark.parametrize("policy", ["runtime_default", "match_output", "match_condition"])
def test_geometry_models_revalidate_json_arrays_to_equal_models(policy: str) -> None:
    from image_correction.qwen_condition_size import QwenGeometryTransport

    selected = plan(policy, ((1536, 1024), (512, 768)), diagnostic=True)
    measured = observation(selected)
    transport = QwenGeometryTransport(
        geometry=measured,
        source_sha256="a" * 64,
        reference_sha256s=("b" * 64,),
        raw_candidate_sha256="c" * 64,
        capability_id="test-capability",
        provider_id="test-provider",
        model_id="test-model",
        runtime_revision="test-revision",
    )
    for record in (selected, measured, transport):
        assert type(record).model_validate(json.loads(record.model_dump_json())) == record


@given(bad=st.one_of(st.booleans(), st.text(), st.floats(allow_nan=False, allow_infinity=False)))
def test_json_array_geometry_keeps_scalar_elements_strict(bad: Any) -> None:
    payload = json.loads(plan().model_dump_json())
    payload["source_size"][0] = bad
    with pytest.raises(ValidationError) as error:
        QwenSizingPlan.model_validate(payload)
    assert any(e["type"] == "int_type" for e in error.value.errors())


@given(
    side=st.integers(8, 64).map(lambda value: value * 32),
    resolution=st.integers(8, 64).map(lambda value: value * 32),
)
def test_sizing_json_round_trip_property_preserves_policy_and_order(
    side: int, resolution: int
) -> None:
    for policy in ("runtime_default", "match_output", "match_condition"):
        selected = build_sizing_plan(
            policy,
            resolution,
            ((side, side), (512, 768), (768, 512)),
            max_side=4096,
            max_pixels=4096**2,
            max_reference_pixels=2 * 4096**2,
            diagnostic=True,
        )
        measured = observation(selected)
        assert QwenGeometryObservation.model_validate(json.loads(measured.model_dump_json())) == (
            measured
        )


@pytest.mark.parametrize(
    "field,bad",
    [
        ("configured_condition_resolution", "1024"),
        ("effective_condition_resolution", 1248.0),
        ("condition_size_policy", "MATCH_OUTPUT"),
        ("unknown_setting", 1),
    ],
)
def test_json_array_plan_retains_strict_scalars_literals_and_extra_refusal(
    field: str, bad: Any
) -> None:
    payload = json.loads(plan().model_dump_json())
    with pytest.raises(ValidationError):
        QwenSizingPlan.model_validate({**payload, field: bad})


@pytest.mark.parametrize("policy", ["match_output", "match_condition"])
def test_diagnostic_json_arrays_round_trip_without_boolean_coercion(
    tmp_path: Path, policy: str
) -> None:
    from image_correction.qwen_condition_diagnostic import QwenDiagnosticResult

    core, _, _ = configured_backend(tmp_path, policy)
    result = diagnostic_inference(core, request(policy))
    payload = json.loads(result.model_dump_json())
    assert QwenDiagnosticResult.model_validate(payload) == result
    for bad in (1, "true", False):
        with pytest.raises(ValidationError):
            QwenDiagnosticResult.model_validate({**payload, "diagnostic_only": bad})


def test_default_provenance_bytes_omit_optional_geometry_and_source_hash(tmp_path: Path) -> None:
    core, _, _ = configured_backend(tmp_path, "runtime_default")
    result = core.edit_batch((EditorWorkItem(request("runtime_default")),))[0]
    provenance = result.provenance
    assert provenance is not None
    # Nested models (execution_precision) need their JSON form to be dumped by json.dumps.
    payload = provenance.model_dump(mode="json")
    absent = {
        "qwen_geometry",
        "source_sha256",
        "denoise_schedule",
        "source_orientation",
        "reference_transfers",
    }
    assert payload.keys().isdisjoint(absent)
    expected = {name: payload[name] for name in type(provenance).model_fields if name not in absent}
    assert (
        provenance.model_dump_json().encode()
        == json.dumps(expected, separators=(",", ":")).encode()
    )


@pytest.mark.parametrize("field", ["source_sha256", "reference_sha256s", "raw_candidate_sha256"])
def test_http_geometry_extension_refuses_each_foreign_hash_independently(
    tmp_path: Path, field: str
) -> None:
    from image_correction.editor_source_media import orient_edit_source
    from image_correction.image_transfer import ImageTransferRecord
    from image_correction.qwen_condition_size import QwenGeometryTransport

    core, _, _ = configured_backend(tmp_path, "match_output")
    core.config = replace(
        core.config,
        reference_evaluation_enabled=True,
        reference_hard_limit=1,
        reference_soft_limit=1,
    )
    sent = png_bytes(512, 768, (4, 5, 6))
    original = png_bytes(1024, 1536, (4, 5, 6))
    req = request("match_output", references=(sent,))
    result = core.edit_batch((EditorWorkItem(req),))[0]
    wire = images_edit_response(result, req, max_output_bytes=1_000_000)
    parser = _OpenAIImagesValidationCore()
    parser._config = SimpleNamespace(
        max_response_bytes=2_000_000,
        max_candidate_bytes=1_000_000,
        max_output_pixels=2048**2,
        output_format="png",
        prompt_contract=contract("match_output"),
    )
    original_req = request("match_output", references=(original,))
    orientation = orient_edit_source(req.source.data, "preserve_bytes", max_image_pixels=2048**2)
    media = {
        "output_size": req.source.descriptor.size,
        "source_orientation": orientation.record,
        "reference_transfers": (ImageTransferRecord.of(original, (1024, 1536), sent, (512, 768)),),
    }
    assert (
        parser._parse_response(original_req, wire, **media).status is EditorResultStatus.COMPLETED
    )
    wire["x_qwen_geometry_record"][field] = (
        [hashlib.sha256(original).hexdigest()] if field == "reference_sha256s" else "0" * 64
    )

    # The extension remains internally valid; only the request/response binding differs.
    QwenGeometryTransport.model_validate_json(json.dumps(wire["x_qwen_geometry_record"]))
    rejected = parser._parse_response(original_req, wire, **media)
    assert rejected.reason_codes == ("geometry_record_digest_mismatch",)


def test_qualification_compares_full_plan_even_when_policy_and_output_agree() -> None:
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "qwen-image"
    ]
    payload = local.model_dump()
    for key in ("qwen_image", "prompt_contract"):
        payload[key]["condition_size_policy"] = "match_output"
    local = LocalEditorSettings.model_validate(payload)
    sizes = ((1536, 1024),)
    valid = qualification._local_sizing_plan(local, sizes)
    qualification._require_geometry_observation(observation(valid), local, sizes, sizes[0])
    # A ignores the configured scalar for geometry, so this foreign plan has identical
    # measured sizes and policy, but a different (self-consistent) configuration binding.
    foreign = QwenSizingPlan.model_validate(
        {**valid.model_dump(), "configured_condition_resolution": 512}
    )
    with pytest.raises(qualification.Qwen21QualificationError, match="policy mismatch"):
        qualification._require_geometry_observation(observation(foreign), local, sizes, sizes[0])


def test_diagnostic_process_refuses_production_entry_before_compute() -> None:
    process = object.__new__(QwenDiagnosticProcess)
    with pytest.raises(LocalEditorError, match="operator run method"):
        process.edit_batch(())


@pytest.mark.parametrize("field", ["source", "prompt_file", "output_directory"])
def test_comparison_paths_outside_root_fail_before_any_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    setattr(arguments, field, "../outside")
    with pytest.raises(ValueError):
        module.compare(arguments)
    assert children == []


def test_comparison_existing_output_refuses_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    output = tmp_path / arguments.output_directory
    output.mkdir()
    sentinel = output / "sentinel"
    sentinel.write_bytes(b"keep")
    with pytest.raises(ValueError, match="must be new"):
        module.compare(arguments)
    assert children == [] and sentinel.read_bytes() == b"keep"


def test_comparison_operational_failure_preserves_report_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    process_type = module.QwenDiagnosticProcess

    def fail(self: Any, req: Any) -> None:
        raise LocalEditorError("out_of_memory", "labelled operational failure")

    monkeypatch.setattr(process_type, "run", fail)
    report = module.compare(arguments)
    assert report["arms"]["A"]["error_code"] == "out_of_memory"
    assert report["arms"]["B"]["status"] == "not_run" and len(children) == 1
    assert children[0].closed
    assert (tmp_path / "runs/comparison/manifest.json").exists()


def test_active_qwen_profiles_explicitly_declare_default() -> None:
    import yaml

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "condition_resolution" in value:
                assert value["condition_size_policy"] == "runtime_default"
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for name in ("dev.yaml", "qwen-image-2-1.example.yaml"):
        walk(yaml.safe_load((ROOT / "configs" / name).read_text(encoding="utf-8")))


def test_observer_rejects_mismatch_before_encoder_runs() -> None:
    class EncoderDouble:
        def __init__(self) -> None:
            self.calls = 0

        def encode_prompt(self, **kwargs: Any) -> None:
            self.calls += 1

        def prepare_latents(self, **kwargs: Any) -> None:
            self.calls += 1

    pipeline = EncoderDouble()
    with (
        pytest.raises(QwenSizingError, match="observed_condition_mismatch"),
        observe_condition_geometry(pipeline, plan()),
    ):
        pipeline.encode_prompt(image=[Image.new("RGB", (256, 256))])
    assert pipeline.calls == 0


@pytest.mark.parametrize("size", [(True, 1024), (0, 1024), (-1, 256), (10**1000, 1)])
def test_scalar_lookup_invalid_geometry_is_structured(size: tuple[int, int]) -> None:
    with pytest.raises(QwenSizingError, match="invalid_condition_geometry"):
        exact_condition_scalar(*size)


def test_child_environment_binds_source_and_disables_dependency_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.editor_process as process_module

    monkeypatch.setattr(process_module, "project_editor_python", lambda _: Path(sys.executable))
    monkeypatch.setattr(process_module, "validate_managed_cuda_environment", lambda: None)
    env = process_module.project_editor_environment(process_config(qwen_config(tmp_path)))
    assert env["PYTHONNOUSERSITE"] == "1" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    # The child imports this process's package root (``process_origin``).
    assert Path(env["PYTHONPATH"]) == package_root()
    assert env[PARENT_PACKAGE_ROOT] == str(package_root())
    assert Path(env["TMP"]).is_relative_to(tmp_path)


def test_sampling_nondefault_interval_reaches_the_real_wait() -> None:
    sampler = qualification._ResourceSampler(
        0, lambda: (), deadline_seconds=1.0, sample_interval_seconds=0.037
    )
    seen = []
    sampler._stop = SimpleNamespace(wait=lambda seconds: seen.append(seconds) or True)
    sampler._run()
    assert seen == [0.037]


def test_comparison_junction_or_link_escape_refuses_before_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    assert outside.resolve().is_relative_to(ROOT / ".tmp")
    outside.mkdir()
    (outside / "source.png").write_bytes(png_bytes(1536, 1024, (1, 2, 3)))
    link = tmp_path / "runs/linked"
    if sys.platform == "win32":
        result = subprocess.run(
            [os.environ["COMSPEC"], "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            check=False,
        )
        if result.returncode:
            pytest.skip("test-owned junction creation is unavailable")
    else:
        link.symlink_to(outside, target_is_directory=True)
    try:
        arguments.source = "runs/linked/source.png"
        with pytest.raises(ValueError):
            module.compare(arguments)
        assert not children and (outside / "source.png").is_file()
    finally:
        if sys.platform == "win32":
            link.rmdir()
        else:
            link.unlink()


@pytest.mark.parametrize("policy", ["runtime_default", "match_output", "match_condition"])
def test_shared_prompt_plan_preserves_default_and_refuses_production_b(policy: str) -> None:
    kwargs = {
        "condition_sizes": ((1536, 1024), (512, 768), (768, 512)),
        "target_size": (1536, 1024),
        "max_side": 2048,
        "max_pixels": 2048**2,
        "max_reference_pixels": 2048**2,
    }
    if policy == "match_condition":
        with pytest.raises(QwenSizingError, match="condition_output_size_mismatch"):
            prompt_sizing_plan(contract(policy), **kwargs)
    else:
        sizing_plan = prompt_sizing_plan(contract(policy), **kwargs)
        if policy == "runtime_default":
            assert sizing_plan is None
        else:
            assert sizing_plan == plan(sizes=kwargs["condition_sizes"])


@pytest.mark.parametrize("policy", ["runtime_default", "match_output"])
def test_shared_plan_propagates_through_pre_review_and_adapter(
    monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    from test_audit_plan import valid_plan, validate
    from test_openai_images_editor import config, evidence

    import image_correction.correction_production as production
    from image_correction.editor_contracts import (
        CancellationSupport,
        ConcurrencyMode,
        MaskTransport,
    )
    from image_correction.openai_images_editor import (
        compile_images_edit_instruction,
        managed_listener_budget,
    )
    from image_correction.qwen_prompt_contract import QWEN_PROMPT_RUNTIME_REVISION

    counted: list[dict[str, Any]] = []

    class RecordingCounter(QwenPromptCounter):
        def check(self, prompt: str, **kwargs: Any) -> Any:
            counted.append(kwargs)
            return super().check(prompt, **kwargs)

    counter = RecordingCounter(FakeTokenizer(), contract(policy, resolution=512))
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    audit_plan = validate(payload)
    from image_correction.prompt_budget import PromptBudgetRoute

    route = PromptBudgetRoute(
        route_id="qwen",
        model_family=counter.model_family,
        counter=counter,
        projection="qwen_image_indexed_v1",
        mask_transport=MaskTransport.NONE,
        max_prompt_characters=65536,
        max_reference_images=0,
        size_multiple=32,
        max_resolution=None,
        reference_tag_style="qwen_angle",
    )
    assert (
        production._route_budget_finding(
            {"qwen": route}, "qwen", audit_plan, ImageSize(width=1536, height=1024), None
        )
        is None
    )
    pre_review = counted.pop()

    req = request(policy)
    caps = _qwen_capabilities().model_copy(
        update={
            "provider_id": "project-editor-serve",
            "prompt_contract": counter.contract,
            "runtime_revision": QWEN_PROMPT_RUNTIME_REVISION,
            "concurrency_evidence": None,
            "concurrency_mode": ConcurrencyMode.REQUEST_OVERLAP,
            "cancellation": CancellationSupport.NONE,
        }
    )
    req = req.model_copy(update={"capabilities": caps})
    selected = evidence(
        evidence_revision="openai_images_edit_probe_v7",
        reference_tag_style="qwen_angle",
        extension_fields_tested=frozenset({"seed"}),
        model_variant="qwen-image-2.1",
        capability_id=caps.capability_id,
        backend_id=caps.backend_id,
        provider_id=caps.provider_id,
        model=caps.model_id,
        model_revision=caps.model_revision,
        runtime_id="editor-serve",
        runtime_revision=caps.runtime_revision,
        mask_transport=caps.mask_transport,
        reference_support=caps.reference_support,
        max_reference_images=2,
        observed_reference_images=2,
        canvas_modes=caps.canvas_modes,
        cancellation=caps.cancellation,
        idempotency=caps.idempotency,
        concurrency_mode=caps.concurrency_mode,
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        prompt_contract=counter.contract,
        source_size_multiple=32,
        managed_listener_budget=managed_listener_budget(
            load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_for_route(
                "qwen-image"
            )
        ),
    )
    adapter = AsyncOpenAIImagesEditorAdapter(
        config(
            capability_evidence=selected,
            extension_fields=frozenset({"seed"}),
            model=caps.model_id,
            provider_id=caps.provider_id,
            runtime_id="editor-serve",
            runtime_revision=caps.runtime_revision,
            prompt_contract=counter.contract,
            reference_tag_style="qwen_angle",
            max_reference_images=2,
            max_input_pixels=2048**2,
            max_output_pixels=2048**2,
            max_input_image_bytes=100_000,
            max_total_input_bytes=100_000,
        ),
        lambda: "test-owned-dummy-key",
        transport=SimpleNamespace(),
        prompt_token_counter=counter,
    )
    instruction = compile_images_edit_instruction(
        req, projection="qwen_image_indexed_v1", reference_tag_style="qwen_angle"
    )
    prepared = adapter._prepare_request(req, instruction)
    assert not isinstance(prepared, str), prepared
    assert prepared.prompt == instruction.text and prepared.images[0][1] == req.source.data
    client = counted.pop()
    if policy == "runtime_default":
        assert pre_review["sizing_plan"] is None and client["sizing_plan"] is None
    else:
        assert pre_review["sizing_plan"] == client["sizing_plan"]
        assert client["sizing_plan"].configured_condition_resolution == 512
        assert client["sizing_plan"].effective_condition_resolution == 1248


@given(st.integers(8, 64), st.integers(8, 64))
def test_shared_prompt_plan_binds_exact_target_property(width: int, height: int) -> None:
    size = (width * 32, height * 32)
    kwargs = {
        "condition_sizes": (size,),
        "max_side": 2048,
        "max_pixels": 2048**2,
        "max_reference_pixels": 2048**2,
    }
    try:
        sizing_plan = prompt_sizing_plan(contract("match_output"), target_size=size, **kwargs)
    except QwenSizingError as error:
        assert error.code == "no_exact_condition_scalar"
        return
    assert sizing_plan is not None and sizing_plan.requested_output_size == size
    with pytest.raises(QwenSizingError, match="sizing_plan_mismatch"):
        prompt_sizing_plan(contract("match_output"), target_size=(size[0] + 32, size[1]), **kwargs)


@pytest.mark.parametrize("arm", ["A", "B"])
@pytest.mark.parametrize(
    "stage",
    ["close", "gpu_return", "board", "ports", "sample", "stop", "peaks", "snapshot"],
)
def test_comparison_completed_result_survives_post_result_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: str, stage: str
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    process_type, sampler_type = module.QwenDiagnosticProcess, module._ResourceSampler
    results: dict[str, Any] = {}
    original_run = process_type.run
    output = tmp_path / arguments.output_directory

    def run(self: Any, req: EditRequest) -> Any:
        result = original_run(self, req)
        results[req.request_id.rsplit("-", 1)[1]] = result
        return result

    monkeypatch.setattr(process_type, "run", run)
    method = {
        "close": (process_type, "close"),
        "gpu_return": (module, "_await_gpu_return"),
        "board": (module, "_board_state"),
        "ports": (module, "_listeners"),
        "sample": (sampler_type, "sample_now"),
        "stop": (sampler_type, "stop"),
        "peaks": (sampler_type, "peaks"),
        "snapshot": (process_type, "snapshot"),
    }
    owner, name = method[stage]
    original = getattr(owner, name)

    def fail_after_result(*args: Any, **kwargs: Any) -> Any:
        value = original(*args, **kwargs)
        if arm in results:
            # These must exist before even the first post-result operation can fail.
            assert (output / f"candidate-{arm}.png").is_file()
            assert (output / f"result-{arm}.json").is_file()
            raise RuntimeError("labelled post-result failure")
        return value

    monkeypatch.setattr(owner, name, fail_after_result)
    report = module.compare(arguments)
    entry = report["arms"][arm]
    assert report["status"] == entry["status"] == "failed"
    assert entry["error_code"] == (
        "cleanup_failed" if stage in {"close", "stop", "peaks", "snapshot"} else "RuntimeError"
    )
    assert len(children) == (1 if arm == "A" else 2) and all(child.closed for child in children)
    if arm == "A":
        assert report["arms"]["B"]["status"] == "not_run"
    else:
        assert report["arms"]["A"]["status"] == "completed"
    result = results[arm]
    raw = (output / f"candidate-{arm}.png").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == entry["raw_candidate_sha256"]
    assert entry["raw_candidate_sha256"] == result.raw_candidate_sha256
    assert entry["source_sha256"] == report["source_sha256"] == result.source_sha256
    assert entry["geometry"] == result.geometry.model_dump(mode="json")
    retained = json.loads((output / f"result-{arm}.json").read_text(encoding="utf-8"))
    assert retained["geometry"] == entry["geometry"]
    assert retained["raw_candidate_sha256"] == entry["raw_candidate_sha256"]
    assert retained["wall_seconds"] == entry["wall_seconds"] >= 0
    with Image.open(output / f"candidate-{arm}.png") as image:
        assert image.size == ((1536, 1024) if arm == "A" else (1248, 832))
    if stage != "snapshot":
        timing = json.loads((output / f"timing-{arm}.json").read_text(encoding="utf-8"))
        assert timing == entry["inference_process"]
        assert timing["last_startup_seconds"] == 0.1 and timing["last_inference_seconds"] == 0.2
    assert json.loads((output / f"arm-{arm}.json").read_text(encoding="utf-8")) == json.loads(
        json.dumps(entry)
    )
    assert json.loads((output / "comparison.json").read_text(encoding="utf-8")) == json.loads(
        json.dumps(report)
    )
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest.items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
    assert report["diagnostic_only"] is True and report["production_capability_minted"] is False


@pytest.mark.parametrize("name", ["candidate-A.png", "result-A.json", "timing-A.json"])
def test_comparison_retention_never_overwrites_existing_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    module, arguments, children = comparison_fixture(tmp_path, monkeypatch)
    original = module.QwenDiagnosticProcess.run
    output = tmp_path / arguments.output_directory

    def run(self: Any, req: EditRequest) -> Any:
        result = original(self, req)
        (output / name).write_bytes(b"test-owned-existing-evidence")
        return result

    monkeypatch.setattr(module.QwenDiagnosticProcess, "run", run)
    report = module.compare(arguments)
    assert report["arms"]["A"]["error_code"] == "FileExistsError"
    assert report["arms"]["A"]["status"] == "failed"
    assert report["arms"]["B"]["status"] == "not_run" and len(children) == 1
    assert children[0].closed
    assert (output / name).read_bytes() == b"test-owned-existing-evidence"
