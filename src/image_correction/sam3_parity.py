"""Bounded cached-versus-uncached SAM 3 live parity evidence.

Binary masks use the fixture plan's IoU threshold. PNG hash equality remains diagnostic because
numerically equivalent cached and uncached BF16 paths may move a small boundary.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import io
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Protocol, Self, TypedDict

from PIL import Image, ImageOps
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .config import ResolvedRuntimeSettings, load_runtime_settings
from .masking import validate_mask_png
from .paths import ProjectPathError, resolve_project_path, resolve_project_root
from .resources import TorchPrecisionError, initialize_owned_torch_precision
from .safe_artifact_io import read_at_most
from .sam3_adapter import Sam3Adapter, Sam3AdapterConfig, sam3_adapter_config_from_settings
from .sam3_contracts import SamQuery, SamRequest, SamResponse, SamWorkItem

EVIDENCE_FILENAME = "sam3-cached-uncached-parity.json"


class Sam3ParityError(RuntimeError):
    """A redacted parity-harness failure."""


class ParityFixturePlan(BaseModel):
    """Explicit image/query identities, input budget and comparison choices."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal["sam3-parity-fixture/1"]
    case_id: StrictStr = Field(min_length=1)
    image_path: StrictStr = Field(min_length=1)
    image_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    queries: tuple[SamQuery, ...] = Field(min_length=1)
    max_image_pixels: StrictInt = Field(gt=0)
    score_absolute_tolerance: StrictFloat = Field(ge=0, allow_inf_nan=False)
    mask_iou_minimum: StrictFloat = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_queries_and_probability(self) -> Self:
        if len({query.query_id for query in self.queries}) != len(self.queries):
            raise ValueError("parity query IDs must be unique")
        if self.mask_iou_minimum > 1:
            # Mathematical domain of intersection-over-union, not a deployment ceiling.
            raise ValueError("mask IoU threshold must be a probability")
        return self


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise Sam3ParityError("parity plan contains duplicate JSON keys")
        document[key] = value
    return document


def _load_plan(path: Path, max_bytes: int) -> tuple[ParityFixturePlan, str]:
    with path.open("rb") as handle:
        raw = read_at_most(handle, max_bytes + 1)
    if len(raw) > max_bytes:
        raise Sam3ParityError("parity plan exceeds the configured input frame bound")
    document = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=_unique_keys)
    return ParityFixturePlan.model_validate(document), hashlib.sha256(raw).hexdigest()


class Sam3ParityAdapter(Protocol):
    """Minimal injectable adapter surface used by CPU tests and live execution."""

    def process_batch(self, work_items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]: ...

    def unload(self) -> None: ...


class MaskPairMetric(TypedDict):
    """Typed comparison fields retained in parity evidence."""

    query_index: int
    query_id: str
    candidate_index: int
    cached_mask_sha256: str
    uncached_mask_sha256: str
    hash_equal: bool
    binary_iou: float
    changed_pixel_count: int


@dataclass(frozen=True, slots=True)
class Sam3ParityResult:
    """Public result for one sequential cached/uncached comparison."""

    evidence_path: Path
    passed: bool
    cached_seconds: float
    uncached_seconds: float
    cached_unloaded: bool
    uncached_unloaded: bool


@dataclass(frozen=True, slots=True)
class _ModeResult:
    response: SamResponse
    elapsed_seconds: float
    unloaded: bool


AdapterFactory = Callable[[Sam3AdapterConfig], Sam3ParityAdapter]


def run_sam3_parity(
    resolved: ResolvedRuntimeSettings,
    *,
    fixture: str | Path,
    output_directory: str | Path,
    adapter_factory: AdapterFactory = Sam3Adapter,
    clock: Callable[[], float] = time.perf_counter,
) -> Sam3ParityResult:
    """Run cached then uncached inference and write redacted comparison evidence."""

    segmentation = resolved.settings.segmentation
    if segmentation is None or segmentation.deployment_mode != "managed_local":
        raise Sam3ParityError("SAM 3 parity requires a managed local profile")
    if segmentation.worker_max_frame_bytes is None:
        raise Sam3ParityError("SAM 3 parity needs the configured worker_max_frame_bytes plan bound")
    initialize_owned_torch_precision((segmentation.allow_tf32,), "sam3_parity")
    try:
        fixture_path = resolve_project_path(
            resolved.project_paths.root,
            fixture,
            approved_directories={"configs", "runs"},
            require_exists=True,
        )
        output = resolve_project_path(
            resolved.project_paths.root,
            output_directory,
            approved_directories={"runs"},
        )
    except ProjectPathError as error:
        raise Sam3ParityError(
            "SAM 3 parity plan/output paths must remain under their project directories"
        ) from error
    if not fixture_path.is_file():
        raise Sam3ParityError("SAM 3 parity fixture must be one project-local plan file")
    fixture_plan, fixture_plan_sha256 = _load_plan(
        fixture_path, segmentation.worker_max_frame_bytes
    )
    image_path = resolve_project_path(
        resolved.project_paths.root,
        fixture_plan.image_path,
        approved_directories={"runs"},
        require_exists=True,
    )
    item = _load_fixture(
        image_path,
        segmentation.end_to_end_deadline_seconds,
        segmentation.max_image_bytes,
        fixture_plan,
    )
    output.mkdir(parents=True, exist_ok=True)
    evidence_path = output / EVIDENCE_FILENAME
    base_config = sam3_adapter_config_from_settings(resolved)
    cached_config = replace(base_config, reuse_vision_features=True)
    uncached_config = replace(base_config, reuse_vision_features=False)
    cached: _ModeResult | None = None
    uncached: _ModeResult | None = None
    try:
        with _offline_environment():
            cached = _run_mode(adapter_factory, cached_config, item, clock)
            uncached = _run_mode(adapter_factory, uncached_config, item, clock)
    except Exception as error:
        _write_evidence(
            evidence_path,
            {
                "schema_version": "0.2",
                "evidence_type": "gpu_live",
                "test": "sam3_cached_uncached_parity",
                "passed": False,
                "failure_type": type(error).__name__,
                "fixture_sha256": item.request.image_sha256,
                "fixture_case": fixture_plan.case_id,
                "fixture_plan_sha256": fixture_plan_sha256,
                "source_persisted": False,
                "raw_payload_persisted": False,
                "network_allowed": False,
                "credential_loaded": False,
                "cached_unloaded": cached.unloaded if cached is not None else None,
                "uncached_unloaded": uncached.unloaded if uncached is not None else None,
            },
        )
        if isinstance(error, Sam3ParityError):
            raise
        raise Sam3ParityError("SAM 3 parity execution failed") from error

    mask_metrics = _mask_pair_metrics(item, cached.response, uncached.response)
    minimum_iou = min((metric["binary_iou"] for metric in mask_metrics), default=None)
    cached_summary = _response_summary(item, cached.response)
    uncached_summary = _response_summary(item, uncached.response)
    differences = _compare_summaries(
        cached_summary, uncached_summary, fixture_plan.score_absolute_tolerance
    )
    for metric in mask_metrics:
        if metric["binary_iou"] < fixture_plan.mask_iou_minimum:
            differences.append(
                f"query[{metric['query_index']}].candidate[{metric['candidate_index']}].mask_iou"
            )
    if cached.response.provenance != uncached.response.provenance:
        differences.append("provenance")
    passed = not differences and cached.unloaded and uncached.unloaded
    evidence = {
        "schema_version": "0.2",
        "evidence_type": "gpu_live",
        "test": "sam3_cached_uncached_parity",
        "passed": passed,
        "profile": resolved.settings.profile,
        "fixture_sha256": item.request.image_sha256,
        "fixture_case": fixture_plan.case_id,
        "fixture_plan_sha256": fixture_plan_sha256,
        "image_size": [item.request.image_width, item.request.image_height],
        "query_texts": [query.text for query in item.request.queries],
        "comparison": {
            "exact_fields": ["status", "candidate_count", "box_xyxy"],
            "score_absolute_tolerance": fixture_plan.score_absolute_tolerance,
            "mask_hash_equality_is_diagnostic_only": True,
            "mask_iou_minimum": fixture_plan.mask_iou_minimum,
            "minimum_binary_iou": minimum_iou,
            "changed_pixel_count": sum(
                int(metric["changed_pixel_count"]) for metric in mask_metrics
            ),
            "mask_pairs": mask_metrics,
            "differences": differences,
        },
        "cached": {
            "reuse_vision_features": True,
            "elapsed_seconds": round(cached.elapsed_seconds, 6),
            "unloaded": cached.unloaded,
            "results": cached_summary,
        },
        "uncached": {
            "reuse_vision_features": False,
            "elapsed_seconds": round(uncached.elapsed_seconds, 6),
            "unloaded": uncached.unloaded,
            "results": uncached_summary,
        },
        "provenance": cached.response.provenance.model_dump(mode="json"),
        "source_persisted": False,
        "raw_payload_persisted": False,
        "network_allowed": False,
        "credential_loaded": False,
    }
    _write_evidence(evidence_path, evidence)
    return Sam3ParityResult(
        evidence_path=evidence_path,
        passed=passed,
        cached_seconds=cached.elapsed_seconds,
        uncached_seconds=uncached.elapsed_seconds,
        cached_unloaded=cached.unloaded,
        uncached_unloaded=uncached.unloaded,
    )


def _run_mode(
    adapter_factory: AdapterFactory,
    config: Sam3AdapterConfig,
    item: SamWorkItem,
    clock: Callable[[], float],
) -> _ModeResult:
    adapter = adapter_factory(config)
    response: SamResponse | None = None
    elapsed = 0.0
    failure: Exception | None = None
    unloaded = False
    try:
        started = clock()
        responses = tuple(adapter.process_batch((item,)))
        elapsed = clock() - started
        if len(responses) != 1:
            raise Sam3ParityError("SAM 3 parity adapter returned the wrong result count")
        response = responses[0]
    except Exception as error:
        failure = error
    finally:
        try:
            adapter.unload()
            unloaded = True
        except Exception as error:
            if failure is None:
                failure = error
    if failure is not None:
        raise Sam3ParityError("SAM 3 parity mode failed and was released") from failure
    if response is None or not unloaded:
        raise Sam3ParityError("SAM 3 parity mode did not produce a released result")
    return _ModeResult(response=response, elapsed_seconds=elapsed, unloaded=unloaded)


def _load_fixture(
    path: Path, timeout_seconds: float, max_image_bytes: int, plan: ParityFixturePlan
) -> SamWorkItem:
    try:
        with path.open("rb") as handle:
            data = read_at_most(handle, max_image_bytes + 1)
    except OSError as error:
        raise Sam3ParityError("SAM 3 parity fixture could not be read") from error
    if not 0 < len(data) <= max_image_bytes:
        raise Sam3ParityError("SAM 3 parity fixture exceeds its configured bound")
    if hashlib.sha256(data).hexdigest() != plan.image_sha256:
        raise Sam3ParityError("SAM 3 parity fixture digest differs from its plan")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width * opened.height > plan.max_image_pixels:
                raise Sam3ParityError("SAM 3 parity fixture exceeds its configured pixel bound")
            opened.load()
            width, height = ImageOps.exif_transpose(opened).size
    except (OSError, ValueError) as error:
        raise Sam3ParityError("SAM 3 parity fixture is not a readable image") from error
    request = SamRequest(
        request_id="sam3-cached-uncached-parity",
        image_id="sam3-parity-source",
        image_sha256=hashlib.sha256(data).hexdigest(),
        image_width=width,
        image_height=height,
        queries=plan.queries,
        timeout_seconds=timeout_seconds,
    )
    return SamWorkItem(request=request, image_bytes=data)


def _response_summary(item: SamWorkItem, response: SamResponse) -> list[dict[str, object]]:
    if response.request_id != item.request.request_id or response.image_id != item.request.image_id:
        raise Sam3ParityError("SAM 3 parity response identity is invalid")
    if len(response.results) != len(item.request.queries):
        raise Sam3ParityError("SAM 3 parity response query count is invalid")
    summaries: list[dict[str, object]] = []
    for query, result in zip(item.request.queries, response.results, strict=True):
        if result.query_id != query.query_id:
            raise Sam3ParityError("SAM 3 parity response query identity is invalid")
        summaries.append(
            {
                "query_id": result.query_id,
                "status": result.status,
                "candidate_count": len(result.candidates),
                "candidates": [
                    {
                        "mask_sha256": candidate.mask_sha256,
                        "box_xyxy": [
                            candidate.box.x0,
                            candidate.box.y0,
                            candidate.box.x1,
                            candidate.box.y1,
                        ],
                        "score": candidate.score,
                    }
                    for candidate in result.candidates
                ],
            }
        )
    return summaries


def _compare_summaries(
    cached: Sequence[Mapping[str, object]],
    uncached: Sequence[Mapping[str, object]],
    score_tolerance: float,
) -> list[str]:
    differences: list[str] = []
    if len(cached) != len(uncached):
        return ["query_count"]
    for index, (left, right) in enumerate(zip(cached, uncached, strict=True)):
        for field in ("query_id", "status", "candidate_count"):
            if left.get(field) != right.get(field):
                differences.append(f"query[{index}].{field}")
        left_candidates = left.get("candidates")
        right_candidates = right.get("candidates")
        if not isinstance(left_candidates, list) or not isinstance(right_candidates, list):
            differences.append(f"query[{index}].candidates")
            continue
        if len(left_candidates) != len(right_candidates):
            continue
        for candidate_index, (left_candidate, right_candidate) in enumerate(
            zip(left_candidates, right_candidates, strict=True)
        ):
            if not isinstance(left_candidate, Mapping) or not isinstance(right_candidate, Mapping):
                differences.append(f"query[{index}].candidate[{candidate_index}]")
                continue
            for field in ("box_xyxy",):
                if left_candidate.get(field) != right_candidate.get(field):
                    differences.append(f"query[{index}].candidate[{candidate_index}].{field}")
            left_score = left_candidate.get("score")
            right_score = right_candidate.get("score")
            if (
                not isinstance(left_score, (int, float))
                or not isinstance(right_score, (int, float))
                or abs(float(left_score) - float(right_score)) > score_tolerance
            ):
                differences.append(f"query[{index}].candidate[{candidate_index}].score")
    return differences


def _mask_pair_metrics(
    item: SamWorkItem,
    cached: SamResponse,
    uncached: SamResponse,
) -> list[MaskPairMetric]:
    metrics: list[MaskPairMetric] = []
    for query_index, (left_result, right_result) in enumerate(
        zip(cached.results, uncached.results, strict=True)
    ):
        for candidate_index, (left, right) in enumerate(
            zip(left_result.candidates, right_result.candidates, strict=False)
        ):
            left_png = _decode_mask(left.mask_png_base64)
            right_png = _decode_mask(right.mask_png_base64)
            validate_mask_png(
                left_png,
                width=item.request.image_width,
                height=item.request.image_height,
            )
            validate_mask_png(
                right_png,
                width=item.request.image_width,
                height=item.request.image_height,
            )
            with (
                Image.open(io.BytesIO(left_png)) as left_image,
                Image.open(io.BytesIO(right_png)) as right_image,
            ):
                left_pixels = left_image.convert("L").tobytes()
                right_pixels = right_image.convert("L").tobytes()
            intersection = 0
            union = 0
            changed = 0
            for left_pixel, right_pixel in zip(left_pixels, right_pixels, strict=True):
                left_selected = left_pixel == 255
                right_selected = right_pixel == 255
                intersection += int(left_selected and right_selected)
                union += int(left_selected or right_selected)
                changed += int(left_pixel != right_pixel)
            if union == 0:
                raise Sam3ParityError("SAM 3 parity mask pair has no selected pixels")
            metrics.append(
                {
                    "query_index": query_index,
                    "query_id": left_result.query_id,
                    "candidate_index": candidate_index,
                    "cached_mask_sha256": left.mask_sha256,
                    "uncached_mask_sha256": right.mask_sha256,
                    "hash_equal": left.mask_sha256 == right.mask_sha256,
                    "binary_iou": intersection / union,
                    "changed_pixel_count": changed,
                }
            )
    return metrics


def _decode_mask(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as error:
        raise Sam3ParityError("SAM 3 parity mask payload is invalid") from error


def _write_evidence(path: Path, payload: Mapping[str, object]) -> None:
    encoded = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    try:
        with path.open("xb") as handle:
            handle.write(encoded)
            handle.flush()
    except FileExistsError as error:
        raise Sam3ParityError("SAM 3 parity evidence path already exists") from error


@contextmanager
def _offline_environment() -> Any:
    keys = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    previous = {key: os.environ.get(key) for key in keys}
    os.environ.update(dict.fromkeys(keys, "1"))
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _require_project_venv(project_root: Path, *, prefix: str | Path | None = None) -> None:
    active = Path(prefix or sys.prefix).resolve(strict=False)
    expected = (project_root / ".venv").resolve(strict=False)
    if active != expected:
        raise Sam3ParityError("SAM 3 parity must run through the project .venv interpreter")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare cached and uncached SAM 3 inference.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--fixture", required=True, help="project-local parity fixture plan JSON")
    parser.add_argument("--output-dir", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the explicit local parity command without reading service credentials."""

    arguments = _parser().parse_args(argv)
    try:
        project_root = resolve_project_root(arguments.project_root)
        _require_project_venv(project_root)
        resolved = load_runtime_settings(arguments.config, project_root)
        result = run_sam3_parity(
            resolved,
            fixture=arguments.fixture,
            output_directory=arguments.output_dir,
        )
    except (OSError, ValueError, Sam3ParityError, TorchPrecisionError) as error:
        print(f"SAM 3 parity failed: {type(error).__name__}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "passed": result.passed,
                "evidence_path": str(result.evidence_path.relative_to(project_root)),
                "cached_seconds": round(result.cached_seconds, 6),
                "uncached_seconds": round(result.uncached_seconds, 6),
            },
            sort_keys=True,
        )
    )
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
