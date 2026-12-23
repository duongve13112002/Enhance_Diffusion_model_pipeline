"""CPU validation tests for immutable SDXL qualification evidence."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError
from test_editor_smoke import _successful_run
from test_local_editor import backend_config

import image_correction.editor_smoke as smoke
from image_correction.editor_smoke import (
    EditorLiveSmokeError,
    GpuBoardSample,
    GpuRuntimeIdentity,
    QualificationCallEvidence,
    QualificationChildEvidence,
    ResourceEvidence,
    SdxlQualificationPlan,
    SdxlQualificationReport,
    SdxlRuntimeIdentity,
)
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from tests.support.qualification import TEST_QUALIFICATION


def runtime_payload(**updates: object) -> dict[str, object]:
    values: dict[str, object] = {
        "diffusers_version": "0.41.0.dev0",
        "torch_version": "2.14.0+cu130",
        "torch_cuda_version": "13.0",
        "device": "cuda",
        "dtype": "float16",
        "gpu_ids": (0,),
        "gpu_devices": (
            GpuRuntimeIdentity(
                index=0,
                name="Test GPU",
                memory_total_mib=8_192,
                driver_version="999.1",
            ),
        ),
    }
    values.update(updates)
    return values


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"gpu_ids": (), "gpu_devices": ()}, "incomplete"),
        ({"gpu_ids": (1,)}, "incomplete"),
        ({"torch_cuda_version": None}, "Torch CUDA"),
        (
            {
                "device": "cpu",
                "torch_cuda_version": None,
            },
            "cannot claim GPUs",
        ),
    ],
)
def test_runtime_identity_rejects_invented_device_evidence(
    updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        SdxlRuntimeIdentity.model_validate(runtime_payload(**updates))
    cpu = SdxlRuntimeIdentity.model_validate(
        runtime_payload(
            device="cpu",
            torch_cuda_version=None,
            gpu_ids=(),
            gpu_devices=(),
        )
    )
    assert cpu.device == "cpu"


@pytest.mark.parametrize("version", ["0.40.0", "0.41.0", "0.41.0.dev1", ""])
def test_runtime_identity_rejects_a_diffusers_version_other_than_the_pin(version: str) -> None:
    with pytest.raises(ValidationError, match="diffusers_version"):
        SdxlRuntimeIdentity.model_validate(runtime_payload(diffusers_version=version))


@pytest.mark.parametrize(
    "updates",
    [
        {"case_names": ("empty", "full"), "batch_size": 1},
        {"started_monotonic": 2.0, "ended_monotonic": 1.0},
    ],
)
def test_call_evidence_rejects_inconsistent_batch_timing(updates: dict[str, object]) -> None:
    values: dict[str, object] = {
        "case_names": ("empty",),
        "batch_size": 1,
        "native_list_inputs": True,
        "single_pipeline_call": True,
        "started_monotonic": 1.0,
        "ended_monotonic": 2.0,
    }
    values.update(updates)
    with pytest.raises(ValidationError, match="inconsistent"):
        QualificationCallEvidence.model_validate(values)


def test_child_resource_and_report_semantic_gates(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, output, _ = _successful_run(project_tmp, monkeypatch, output_name="validator-source")
    payload = json.loads((output / "sdxl-editor-qualification.json").read_bytes())
    child = {
        "runtime": payload["runtime"],
        "cases": payload["cases"],
        "calls": payload["calls"],
        "precision_owner": payload["precision_owner"],
        "inference_complete": True,
    }

    incomplete = copy.deepcopy(child)
    incomplete["cases"] = incomplete["cases"][:-1]
    with pytest.raises(ValidationError, match="incomplete"):
        QualificationChildEvidence.model_validate(incomplete)
    no_batch = copy.deepcopy(child)
    no_batch["calls"] = no_batch["calls"][:-1]
    with pytest.raises(ValidationError, match="two-item"):
        QualificationChildEvidence.model_validate(no_batch)
    duplicate_batch = copy.deepcopy(child)
    duplicate_batch["calls"].append(copy.deepcopy(duplicate_batch["calls"][-1]))
    with pytest.raises(ValidationError, match="two-item"):
        QualificationChildEvidence.model_validate(duplicate_batch)

    resources = payload["resources"]
    resource_mutations: list[tuple[str, object]] = [
        ("after_board_gpu", []),
        ("peak_board_used_mib", []),
    ]
    for field, value in resource_mutations:
        changed = copy.deepcopy(resources)
        changed[field] = value
        with pytest.raises(ValidationError, match="return near baseline"):
            ResourceEvidence.model_validate(changed)
    for field, value in (
        ("name", "Different GPU"),
        ("driver_version", "different"),
        ("memory_total_mib", 1),
        ("memory_used_mib", 10_000),
    ):
        changed = copy.deepcopy(resources)
        changed["after_board_gpu"][0][field] = value
        with pytest.raises(ValidationError, match="return near baseline"):
            ResourceEvidence.model_validate(changed)
    low_peak = copy.deepcopy(resources)
    low_peak["peak_board_used_mib"] = [0]
    with pytest.raises(ValidationError, match="peak resource"):
        ResourceEvidence.model_validate(low_peak)

    report_mutations: list[tuple[object, str]] = []
    changed = copy.deepcopy(payload)
    changed["cases"] = changed["cases"][:-1]
    report_mutations.append((changed, "partial case"))
    changed = copy.deepcopy(payload)
    next(item for item in changed["cases"] if item["name"] == "empty")["mean_absolute_error"] = 20
    report_mutations.append((changed, "empty-mask"))
    changed = copy.deepcopy(payload)
    next(item for item in changed["cases"] if item["name"] == "full")["mean_absolute_error"] = 0
    report_mutations.append((changed, "full-mask"))
    for field, value in (
        ("inside_mask_mae", None),
        ("inside_mask_mae", 0),
        ("outside_mask_mae", 100),
    ):
        changed = copy.deepcopy(payload)
        next(item for item in changed["cases"] if item["name"] == "partial")[field] = value
        report_mutations.append((changed, "partial-mask"))
    changed = copy.deepcopy(payload)
    changed["cases"][0]["width"] += 1
    report_mutations.append((changed, "source geometry"))
    changed = copy.deepcopy(payload)
    changed["calls"] = [item for item in changed["calls"] if item["batch_size"] != 2]
    report_mutations.append((changed, "list-batch"))
    for changed, message in report_mutations:
        with pytest.raises(ValidationError, match=message):
            SdxlQualificationReport.model_validate(changed)


def board_sample(
    *,
    index: int = 0,
    name: str = "Test GPU",
    used: int = 100,
    total: int = 8_192,
    driver: str = "999.1",
) -> GpuBoardSample:
    return GpuBoardSample(
        index=index,
        name=name,
        memory_total_mib=total,
        driver_version=driver,
        memory_used_mib=used,
    )


def test_resource_helpers_require_matching_topology_and_track_each_device_peak() -> None:
    baseline = (board_sample(index=0, used=100), board_sample(index=1, used=200))
    assert smoke._resources_returned(
        baseline,
        (board_sample(index=0, used=101), board_sample(index=1, used=201)),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        baseline,
        (board_sample(index=0),),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        baseline,
        (board_sample(index=0, name="wrong"), board_sample(index=1, used=200)),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        baseline,
        (board_sample(index=0, driver="wrong"), board_sample(index=1, used=200)),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        baseline,
        (board_sample(index=0, total=1), board_sample(index=1, used=200)),
        qualification=TEST_QUALIFICATION,
    )
    assert not smoke._resources_returned(
        baseline,
        (board_sample(index=0, used=1_000), board_sample(index=1, used=200)),
        qualification=TEST_QUALIFICATION,
    )
    samples = (
        (board_sample(index=1, used=2),),
        (board_sample(index=0, used=4), board_sample(index=1, used=3)),
    )
    assert smoke._peak_gpu_used(samples) == (4, 3)
    assert smoke._peak_gpu_used(()) == ()


def test_image_metric_mask_and_evidence_io_helpers_fail_closed(project_tmp: Path) -> None:
    source = Image.new("RGB", (4, 4), (0, 0, 0))
    candidate = Image.new("RGB", (4, 4), (30, 30, 30))
    empty = Image.new("L", (4, 4), 0)
    full = Image.new("L", (4, 4), 255)
    mixed = empty.copy()
    mixed.putpixel((0, 0), 255)
    assert smoke._difference_metrics(source, candidate, empty) == (30.0, None, 30.0)
    assert smoke._difference_metrics(source, candidate, full) == (30.0, 30.0, None)
    assert smoke._difference_metrics(source, candidate, mixed) == (30.0, 30.0, 30.0)
    with pytest.raises(ValueError, match="geometry"):
        smoke._difference_metrics(source, Image.new("RGB", (2, 2)), empty)
    for name, mask in (("empty", full), ("full", empty), ("partial", empty)):
        with pytest.raises(EditorLiveSmokeError, match="mask convention"):
            smoke._validate_mask_shape(name, mask)

    image_path = project_tmp / "image.png"
    smoke._write_image_new(image_path, source)
    assert smoke._open_image(image_path, "L").mode == "L"
    with pytest.raises(FileExistsError):
        smoke._write_image_new(image_path, source)
    evidence_path = project_tmp / "evidence.json"
    smoke._write_new_json(evidence_path, {"index": 0, "name": "GPU"})
    assert smoke._read_bounded(evidence_path).endswith(b"\n")

    for data in (b'{"x":1,"x":2}', b'{"x":NaN}', b"[]"):
        with pytest.raises(EditorLiveSmokeError, match="evidence is invalid"):
            smoke._validate_json(data, GpuRuntimeIdentity)


def test_smoke_creation_flags_fail_closed_without_windows_hidden_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke.sys, "platform", "linux")
    assert smoke._creation_flags() == 0
    monkeypatch.setattr(smoke.sys, "platform", "win32")
    monkeypatch.delattr(smoke.subprocess, "CREATE_NO_WINDOW", raising=False)
    with pytest.raises(EditorLiveSmokeError, match="hidden child"):
        smoke._creation_flags()


def test_qualification_child_executes_exact_four_call_contract_without_model(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise child orchestration with a CPU fake at the model boundary only."""

    runs = project_tmp / "runs"
    output = runs / "child-output"
    output.mkdir(parents=True)
    (project_tmp / ".venv").mkdir()
    source_path = runs / "source.png"
    source = Image.new("RGB", (64, 80), (10, 20, 30))
    smoke._write_image_new(source_path, source)
    masks = smoke._write_masks(output, source.width, source.height)
    config = backend_config(
        project_tmp,
        source_max_side=128,
        source_max_pixels=16_384,
    )
    plan = SdxlQualificationPlan(
        project_root=project_tmp,
        output_directory=output,
        backend=config,
        source_path=source_path,
        source_sha256=smoke._sha256(source_path.read_bytes()),
        masks=masks,
        prompt="Perform the bounded qualification edit.",
        timeout_seconds=10.0,
        qualification=TEST_QUALIFICATION,
    )
    launch = runs / "launch.json"
    smoke._write_new_json(launch, smoke._launch_payload(plan))

    class Core:
        def __init__(self) -> None:
            self.batch_sizes: list[int] = []
            self.unloads = 0

        def infer_raw_batch(self, items: object) -> tuple[Image.Image, ...]:
            batch = tuple(items)  # type: ignore[arg-type]
            self.batch_sizes.append(len(batch))
            outputs = []
            for item in batch:
                candidate = item.source.copy()
                changed = Image.new("RGB", candidate.size, (90, 100, 110))
                candidate.paste(changed, mask=item.mask)
                outputs.append(candidate)
            return tuple(outputs)

        def unload(self) -> None:
            self.unloads += 1

    core = Core()
    runtime = SdxlRuntimeIdentity.model_validate(runtime_payload())
    monkeypatch.setattr(smoke.sys, "platform", "win32")
    monkeypatch.setattr(smoke.sys, "prefix", str(project_tmp / ".venv"))
    monkeypatch.setattr(smoke.sys, "base_prefix", str(project_tmp / "base-python"))
    monkeypatch.setattr(
        smoke,
        "_initialize_qualification_backend",
        lambda _, _limit: (runtime, core),
    )

    assert smoke._run_child(launch, 1234) == 0
    assert core.batch_sizes == [1, 1, 1, 2]
    assert core.unloads == 1
    evidence = smoke._read_json_new_contract(
        output / "sdxl-editor-qualification-child.json",
        QualificationChildEvidence,
    )
    assert len(evidence.cases) == 5
    assert not (output / "sdxl-editor-qualification-child-failure.json").exists()


def test_qualification_child_entrypoint_requires_complete_explicit_arguments(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(smoke.sys, "argv", ["editor-smoke"])
    assert smoke.main() == 2
    launch = project_tmp / "launch.json"
    monkeypatch.setattr(
        smoke.sys,
        "argv",
        [
            "editor-smoke",
            "--qualification-child",
            "--parent-pid",
            "123",
            "--launch",
            str(launch),
        ],
    )
    monkeypatch.setattr(
        smoke,
        "_run_child",
        lambda path, parent: 7 if (path, parent) == (launch, 123) else 1,
    )
    # A child its parent did not name a package root for is refused before running.
    monkeypatch.delenv(PARENT_PACKAGE_ROOT, raising=False)
    assert smoke.main() == 2
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    assert smoke.main() == 7


def test_editor_worker_entrypoint_rejects_unsupported_process_ownership(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.editor_worker as worker

    monkeypatch.setattr(
        worker.sys,
        "argv",
        ["editor-worker", "--parent-pid", "123", "--generation", "1", "--launch", "{}"],
    )
    monkeypatch.setattr(worker.sys, "platform", "unsupported")
    assert worker.main() == 2
