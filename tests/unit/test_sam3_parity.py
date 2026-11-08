"""CPU-only tests for cached-versus-uncached SAM 3 parity evidence."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from image_correction.config import resolve_runtime_settings
from image_correction.masking import encode_binary_mask
from image_correction.sam3_adapter import Sam3AdapterConfig
from image_correction.sam3_contracts import (
    PixelBox,
    SamCandidate,
    SamProvenance,
    SamQueryResult,
    SamResponse,
    SamWorkItem,
)
from image_correction.sam3_parity import (
    EVIDENCE_FILENAME,
    ParityFixturePlan,
    Sam3ParityError,
    _load_fixture,
    _load_plan,
    _require_project_venv,
    run_sam3_parity,
)
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)

WIDTH = 64
HEIGHT = 64


def _resolved(project_tmp: Path) -> object:
    root = project_tmp / "sam3-parity-root"
    root.mkdir(exist_ok=True)
    return resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="sam3-parity",
            segmentation=managed_segmentation_settings(),
        ),
        root,
    )


def test_absent_plan_byte_bound_refuses_before_adapter_initialization(project_tmp: Path) -> None:
    from dataclasses import replace

    resolved = _resolved(project_tmp)
    segmentation = resolved.settings.segmentation.model_copy(
        update={"worker_max_frame_bytes": None}
    )
    resolved = replace(
        resolved, settings=resolved.settings.model_copy(update={"segmentation": segmentation})
    )
    with pytest.raises(Sam3ParityError, match="worker_max_frame_bytes"):
        run_sam3_parity(resolved, fixture="configs/no-plan.json", output_directory="runs/no-load")


def _fixture(resolved: object) -> Path:
    root = resolved.project_paths.root  # type: ignore[attr-defined]
    path = root / "runs" / "fixtures" / "mugs-edge-multi.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        path.write_bytes(output.getvalue())
    plan = {
        "schema_version": "sam3-parity-fixture/1",
        "case_id": "CPU double",
        "image_path": path.relative_to(root).as_posix(),
        "image_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "queries": [
            {
                "query_id": "mug",
                "text": "red ceramic mug",
                "selection": "all",
                "max_candidates": 32,
            },
            {"query_id": "bowl", "text": "blue bowl", "selection": "all", "max_candidates": 32},
        ],
        "max_image_pixels": WIDTH * HEIGHT,
        "score_absolute_tolerance": 1e-5,
        "mask_iou_minimum": 0.999,
    }
    plan_path = path.with_suffix(".json")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    return plan_path


@pytest.mark.parametrize("bound", [2**64, 10**100])
def test_parity_readers_do_not_allocate_the_configured_limit(project_tmp: Path, bound: int) -> None:
    resolved = _resolved(project_tmp)
    path = _fixture(resolved)
    plan, digest = _load_plan(path, bound)
    image = resolved.project_paths.root / plan.image_path
    item = _load_fixture(image, 1.0, bound, plan)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert item.image_bytes == image.read_bytes()
    assert item.request.queries == plan.queries


def test_parity_readers_keep_exact_configured_byte_refusals(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    path = _fixture(resolved)
    size = path.stat().st_size
    plan, _ = _load_plan(path, size)
    with pytest.raises(Sam3ParityError, match="frame bound"):
        _load_plan(path, size - 1)
    image = resolved.project_paths.root / plan.image_path
    image_size = image.stat().st_size
    assert _load_fixture(image, 1.0, image_size, plan).image_bytes == image.read_bytes()
    with pytest.raises(Sam3ParityError, match="configured bound"):
        _load_fixture(image, 1.0, image_size - 1, plan)


def _response(item: SamWorkItem, score: float, *, mask_change: str | None = None) -> SamResponse:
    mask_image = Image.new("L", (WIDTH, HEIGHT), 255)
    if mask_change == "minor":
        mask_image.putpixel((WIDTH // 2, HEIGHT // 2), 0)
    elif mask_change == "major":
        for y in range(HEIGHT):
            for x in range(WIDTH // 2, WIDTH):
                mask_image.putpixel((x, y), 0)
    mask = encode_binary_mask(mask_image)
    digest = hashlib.sha256(mask).hexdigest()
    area = mask_image.histogram()[255]
    results = tuple(
        SamQueryResult(
            query_id=query.query_id,
            status="detected",
            candidates=(
                SamCandidate(
                    candidate_id=f"{query.query_id}-0000-mask",
                    query_id=query.query_id,
                    score=score,
                    box=PixelBox(x0=0, y0=0, x1=WIDTH, y1=HEIGHT),
                    area_pixels=area,
                    mask_png_base64=base64.b64encode(mask).decode("ascii"),
                    mask_sha256=digest,
                ),
            ),
        )
        for query in item.request.queries
    )
    return SamResponse(
        request_id=item.request.request_id,
        image_id=item.request.image_id,
        results=results,
        provenance=SamProvenance(
            tf32={
                "requested_allow_tf32": False,
                "cuda_matmul_allow_tf32": False,
                "cudnn_allow_tf32": False,
                "cuda_matmul_fp32_tf32": False,
                "cpu_mkldnn_untouched": True,
            },
            model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
            transformers_version="5.17.0",
            device="cuda",
            dtype="bfloat16",
        ),
    )


class _FakeAdapter:
    def __init__(
        self,
        config: Sam3AdapterConfig,
        records: list[tuple[bool, tuple[str | None, ...]]],
        unloads: list[bool],
        *,
        mismatch: bool = False,
        mask_mismatch: bool = False,
        fail: bool = False,
    ) -> None:
        self.config = config
        self.records = records
        self.unloads = unloads
        self.mismatch = mismatch
        self.mask_mismatch = mask_mismatch
        self.fail = fail

    def process_batch(self, items: tuple[SamWorkItem, ...]) -> tuple[SamResponse, ...]:
        item = items[0]
        self.records.append(
            (
                self.config.reuse_vision_features,
                tuple(query.text for query in item.request.queries),
            )
        )
        if self.fail:
            raise RuntimeError("private model failure")
        score = 0.9 if self.config.reuse_vision_features else 0.900005
        if self.mismatch and not self.config.reuse_vision_features:
            score = 0.91
        mask_change = None
        if not self.config.reuse_vision_features:
            mask_change = "major" if self.mask_mismatch else "minor"
        return (_response(item, score, mask_change=mask_change),)

    def unload(self) -> None:
        self.unloads.append(self.config.reuse_vision_features)


def test_parity_runs_sequential_modes_and_writes_only_redacted_evidence(
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    records: list[tuple[bool, tuple[str | None, ...]]] = []
    unloads: list[bool] = []
    clock_values = iter((0.0, 1.0, 2.0, 4.0))
    output_directory = f"runs/parity-output-{uuid4().hex}"

    result = run_sam3_parity(
        resolved,  # type: ignore[arg-type]
        fixture=fixture.relative_to(resolved.project_paths.root),
        output_directory=output_directory,
        adapter_factory=lambda config: _FakeAdapter(config, records, unloads),
        clock=lambda: next(clock_values),
    )

    assert result.passed
    assert result.cached_seconds == 1.0
    assert result.uncached_seconds == 2.0
    assert records == [
        (True, ("red ceramic mug", "blue bowl")),
        (False, ("red ceramic mug", "blue bowl")),
    ]
    assert unloads == [True, False]
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["comparison"]["score_absolute_tolerance"] == 1e-5
    assert evidence["comparison"]["mask_iou_minimum"] == 0.999
    assert evidence["fixture_plan_sha256"] == hashlib.sha256(fixture.read_bytes()).hexdigest()
    assert evidence["comparison"]["minimum_binary_iou"] == pytest.approx(4095 / 4096)
    assert evidence["comparison"]["changed_pixel_count"] == 2
    assert all(not pair["hash_equal"] for pair in evidence["comparison"]["mask_pairs"])
    assert evidence["comparison"]["differences"] == []
    assert evidence["source_persisted"] is False
    assert evidence["raw_payload_persisted"] is False
    encoded = result.evidence_path.read_text(encoding="utf-8")
    assert fixture.name not in encoded
    assert base64.b64encode(fixture.read_bytes()).decode("ascii") not in encoded


def test_parity_reports_score_difference_and_still_unloads_both_modes(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    records: list[tuple[bool, tuple[str | None, ...]]] = []
    unloads: list[bool] = []
    output_directory = f"runs/parity-mismatch-{uuid4().hex}"

    result = run_sam3_parity(
        resolved,  # type: ignore[arg-type]
        fixture=fixture,
        output_directory=output_directory,
        adapter_factory=lambda config: _FakeAdapter(
            config,
            records,
            unloads,
            mismatch=True,
        ),
    )

    assert not result.passed
    assert unloads == [True, False]
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["comparison"]["differences"] == [
        "query[0].candidate[0].score",
        "query[1].candidate[0].score",
    ]


def test_parity_uses_alternative_queries_and_threshold_from_the_plan(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    document = json.loads(fixture.read_text(encoding="utf-8"))
    document.update(
        case_id="alternative",
        mask_iou_minimum=0.5,
        queries=[
            {
                "query_id": "alternative",
                "text": "green teapot",
                "selection": "all",
                "max_candidates": 32,
            },
        ],
    )
    fixture.write_text(json.dumps(document), encoding="utf-8")
    records: list[tuple[bool, tuple[str | None, ...]]] = []
    result = run_sam3_parity(
        resolved,  # type: ignore[arg-type]
        fixture=fixture,
        output_directory="runs/alternative-parity",
        adapter_factory=lambda config: _FakeAdapter(config, records, [], mask_mismatch=True),
    )
    assert result.passed
    assert records == [(True, ("green teapot",)), (False, ("green teapot",))]
    report = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert report["fixture_case"] == "alternative"
    assert report["comparison"]["mask_iou_minimum"] == 0.5


@pytest.mark.parametrize(
    "key", ["queries", "image_sha256", "score_absolute_tolerance", "mask_iou_minimum"]
)
def test_parity_plan_refuses_missing_choices(project_tmp: Path, key: str) -> None:
    fixture = _fixture(_resolved(project_tmp))
    document = json.loads(fixture.read_text(encoding="utf-8"))
    del document[key]
    with pytest.raises(ValueError):
        ParityFixturePlan.model_validate(document)


def test_parity_refuses_tampered_image_before_loading_an_adapter(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    document = json.loads(fixture.read_text(encoding="utf-8"))
    document["image_sha256"] = "0" * 64
    fixture.write_text(json.dumps(document), encoding="utf-8")

    def forbidden(_config: Sam3AdapterConfig) -> _FakeAdapter:
        raise AssertionError("tampered image reached adapter")

    with pytest.raises(Sam3ParityError, match="digest differs"):
        run_sam3_parity(
            resolved, fixture=fixture, output_directory="runs/tampered", adapter_factory=forbidden
        )  # type: ignore[arg-type]


def test_parity_score_tolerance_is_a_caller_value_with_no_source_ceiling(
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    plan = json.loads(fixture.read_text(encoding="utf-8"))
    for invalid in (-1e-6, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="score_absolute_tolerance"):
            ParityFixturePlan.model_validate({**plan, "score_absolute_tolerance": invalid})
    # Decision 315: a tolerance above the former 1e-3 ceiling is accepted and recorded.
    fixture.write_text(json.dumps({**plan, "score_absolute_tolerance": 0.01}), encoding="utf-8")
    result = run_sam3_parity(
        resolved,  # type: ignore[arg-type]
        fixture=fixture,
        output_directory=f"runs/parity-tolerance-{uuid4().hex}",
        adapter_factory=lambda config: _FakeAdapter(config, [], []),
    )
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["comparison"]["score_absolute_tolerance"] == 0.01


def test_parity_rejects_mask_pairs_below_strict_iou_threshold(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    records: list[tuple[bool, tuple[str | None, ...]]] = []
    unloads: list[bool] = []

    result = run_sam3_parity(
        resolved,  # type: ignore[arg-type]
        fixture=fixture,
        output_directory=f"runs/parity-mask-mismatch-{uuid4().hex}",
        adapter_factory=lambda config: _FakeAdapter(
            config,
            records,
            unloads,
            mask_mismatch=True,
        ),
    )

    assert not result.passed
    assert unloads == [True, False]
    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert evidence["comparison"]["minimum_binary_iou"] == 0.5
    assert evidence["comparison"]["changed_pixel_count"] == WIDTH * HEIGHT
    assert evidence["comparison"]["differences"] == [
        "query[0].candidate[0].mask_iou",
        "query[1].candidate[0].mask_iou",
    ]


def test_runtime_failure_unloads_and_writes_redacted_failure(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    fixture = _fixture(resolved)
    records: list[tuple[bool, tuple[str | None, ...]]] = []
    unloads: list[bool] = []
    output_directory = f"runs/parity-failure-{uuid4().hex}"

    with pytest.raises(Sam3ParityError, match="mode failed"):
        run_sam3_parity(
            resolved,  # type: ignore[arg-type]
            fixture=fixture,
            output_directory=output_directory,
            adapter_factory=lambda config: _FakeAdapter(
                config,
                records,
                unloads,
                fail=True,
            ),
        )

    assert unloads == [True]
    evidence_path = resolved.project_paths.root / output_directory / EVIDENCE_FILENAME
    evidence = evidence_path.read_text(encoding="utf-8")
    assert "private model failure" not in evidence
    assert json.loads(evidence)["passed"] is False


def test_project_venv_enforcement_requires_exact_local_prefix(project_tmp: Path) -> None:
    root = project_tmp / "root"
    root.mkdir(exist_ok=True)
    _require_project_venv(root, prefix=root / ".venv")
    with pytest.raises(Sam3ParityError, match=r"project \.venv"):
        _require_project_venv(root, prefix=project_tmp / "another-environment")


def test_main_reports_precision_startup_refusal_as_error_exit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A refused precision startup is an error (exit 2), not "parity not passed" (exit 1).
    from image_correction import sam3_parity
    from image_correction.resources import TorchPrecisionError

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise TorchPrecisionError("baseline differs")

    monkeypatch.setattr(sam3_parity, "resolve_project_root", lambda root: project_tmp)
    monkeypatch.setattr(sam3_parity, "_require_project_venv", lambda root: None)
    monkeypatch.setattr(sam3_parity, "load_runtime_settings", lambda config, root: object())
    monkeypatch.setattr(sam3_parity, "run_sam3_parity", refuse)
    argv = ["--project-root", "x", "--config", "c", "--fixture", "f", "--output-dir", "o"]
    assert sam3_parity.main(argv) == 2
    assert "TorchPrecisionError" in capsys.readouterr().err
