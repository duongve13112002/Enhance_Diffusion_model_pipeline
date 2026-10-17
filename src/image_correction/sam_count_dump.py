"""SAM 3 count dump: every candidate before thresholding (R-256; R3-SAM-COUNT-SWEEP, decision 330).

The ``sam`` count route keeps only the candidates scoring above one threshold and stores
counts. To learn why it over-counts (note R3-sam3-counting-analysis, section 4) this tool
runs the same SAM 3 artifact through the same runtime loader (``TransformersSam3RuntimeLoader``,
real ``Sam3Model`` and ``Sam3Processor``) and keeps, for every image and phrase of the
registered set, each candidate above a low floor threshold: score, object score, the query's
presence score, box and run-length mask. The offline recount (``sam_count_sweep``) then
sweeps thresholds, stability, overlap dedupe and phrase variants without any model.

The phrase of each trial is the one the stored ``sam`` report's route produced (no VLM call),
plus singular and plural forms and optional hand-labelled English nouns from the profile. A
text-only translation variant needs the configured VLM (GPU) and is recorded ``not_run``.

Lifecycle: one adapter per configured device loads on its first image, a bounded queue feeds
the workers, lines are appended and flushed per image, and every adapter is unloaded when the
queue drains or the run fails, is cancelled or passes its deadline.
"""

from __future__ import annotations

import hashlib
import io
import os
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from PIL import Image, ImageOps

from image_correction.count_qualification import (
    MAX_REPORT_BYTES,
    REPORT_DIRECTORIES,
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    load_report,
    read_image,
    report_route_kind,
    set_digest,
)
from image_correction.editor_contracts import ImageRole
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.resources import TorchPrecisionError, initialize_owned_torch_precision
from image_correction.sam3_adapter import (
    Sam3Adapter,
    Sam3AdapterConfig,
    Sam3AdapterError,
    move_tensor,
    sam3_adapter_config_from_settings,
    select_tensor_rows,
    select_vision_rows,
    sizes_to_tuples,
)
from image_correction.sam_count_dump_records import (
    DUMP_SCHEMA,
    MAX_ERROR_DETAIL,
    VARIANT_KINDS,
    CandidateRecord,
    DumpHeader,
    DumpModel,
    FooterRecord,
    FooterStatus,
    ImageErrorRecord,
    ImageRecord,
    QueryRecord,
    RleRecord,
    SourceReport,
    TrialPhrases,
    VariantKind,
    VariantNotRun,
    encode_line,
)
from image_correction.sam_count_route import concept_phrase
from image_correction.sam_count_sweep_profile import (
    DUMP_DIRECTORIES,
    LoadedProfile,
    VariantSettings,
    resolve_inside,
)
from image_correction.sam_mask_rle import encode_array
from image_correction.sam_phrase_variants import plural_of, singular_of
from image_correction.vlm_selection import identity_digest
from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings

# Setup failures that no retry fixes: the run stops instead of failing every image.
FATAL_ADAPTER_CODES: Final = frozenset(
    {
        "setup_required",
        "dependency_mismatch",
        "unsupported_precision",
        "unsupported_precision_baseline",
    }
)
# Protocol-bound vocabulary of resources.PRECISION_ENTRYPOINTS: this tool is a one-shot CLI.
PRECISION_ENTRYPOINT: Final = "cli"
# Protocol-bound footer reasons of a worker that died or vanished (not adapter codes).
WORKER_CRASHED: Final = "worker_crashed"
WORKER_EXITED: Final = "worker_exited"


class DumpRunError(Exception):
    """The dump cannot start; nothing was loaded or written."""


@dataclass(frozen=True, slots=True)
class ImageWork:
    """One image to count and every phrase asked on it."""

    path: str
    sha256: str
    role: ImageRole
    phrases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DumpPlan:
    trials: tuple[TrialPhrases, ...]
    images: tuple[ImageWork, ...]
    not_run: tuple[VariantNotRun, ...]


@dataclass(frozen=True, slots=True)
class InferenceSettings:
    """What one forward pass needs besides the adapter's own configuration."""

    floor_threshold: float
    mask_threshold: float
    max_candidates: int
    max_queries_per_forward: int
    device: str
    dtype: str
    allow_tf32: bool
    # The runtime profile's setting, honoured as the route's _infer does.
    reuse_vision_features: bool


@dataclass(frozen=True, slots=True)
class DumpOutcome:
    status: FooterStatus
    images_written: int
    images_failed: int
    reason: str | None
    output: Path


def error_detail(error: BaseException) -> str:
    """``ExceptionClass: message``, cut to the record bound."""

    return f"{type(error).__name__}: {error}"[:MAX_ERROR_DETAIL]


def load_source_report(paths: ProjectPaths, relative: str) -> tuple[CountQualificationReport, str]:
    """The stored ``sam`` report under ``runs/`` and its canonical digest (the profile binds it)."""

    try:
        path = paths.resolve(relative, approved_directories=REPORT_DIRECTORIES, require_exists=True)
        with path.open("rb") as handle:
            encoded = handle.read(MAX_REPORT_BYTES + 1)
        if len(encoded) > MAX_REPORT_BYTES:
            raise CountQualificationError("the source report exceeds its size bound")
        digest = identity_digest(
            loads_bounded(encoded.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
        )
    except (ProjectPathError, OSError, ValueError) as error:
        raise CountQualificationError(f"the source report could not be read: {error}") from error
    return load_report(path, expected_sha256=digest), digest


# --- the plan: which phrases on which images -------------------------------------------------


def build_plan(
    count_set: CountVerifierSet, report: CountQualificationReport, variants: VariantSettings
) -> DumpPlan:
    """The phrases of every trial and the distinct images they are counted on.

    The route phrase and its refusal are the stored report's (the dump never calls the
    translator). Raises ``DumpRunError`` unless the report is a ``sam`` report on this set.
    """

    if report_route_kind(report) != "sam":
        raise DumpRunError("the source report is not a sam route report")
    if report.set_sha256 != set_digest(count_set):
        raise DumpRunError("the source report is not on this count set")
    trials = count_set.trials()
    if len(trials) != len(report.rows):
        raise DumpRunError("the source report has one row per claim of the set")
    cases = {case.case_id: case for case in count_set.cases}
    entities = {trial.entity for trial in trials}
    unknown = sorted(set(variants.oracle_nouns) - entities)
    if unknown:
        raise DumpRunError(f"oracle nouns name entity texts the set does not use: {unknown}")
    oracle_phrases: dict[str, str] = {}
    for entity, noun in variants.oracle_nouns.items():
        phrase = concept_phrase(noun)
        if phrase is None:
            raise DumpRunError(f"the oracle noun {noun!r} for {entity!r} is not an accepted phrase")
        oracle_phrases[entity] = phrase

    planned: list[TrialPhrases] = []
    images: dict[str, tuple[str, ImageRole, list[str]]] = {}
    for trial, row in zip(trials, report.rows, strict=True):
        if (trial.case_id, trial.index, trial.claim, trial.candidate_sha256) != (
            row.case_id,
            row.index,
            row.claim,
            row.candidate_sha256,
        ):
            raise DumpRunError(f"row {row.case_id}.{row.index} is not the set's claim")
        route = None if row.sam is None else row.sam.phrase
        refusal = "no_sam_reading" if row.sam is None else row.sam.concept_refusal
        phrases: dict[VariantKind, str | None] = dict.fromkeys(VARIANT_KINDS)
        phrases["route"] = route
        if route is not None and variants.singular:
            phrases["singular"] = concept_phrase(singular_of(route, variants.irregular_plurals))
        if route is not None and variants.plural:
            phrases["plural"] = concept_phrase(plural_of(route, variants.irregular_plurals))
        phrases["oracle"] = oracle_phrases.get(trial.entity)
        planned.append(
            TrialPhrases(
                case_id=trial.case_id, index=trial.index, concept_refusal=refusal, phrases=phrases
            )
        )
        case = cases[trial.case_id]
        wanted = [(case.candidate_image, case.candidate_sha256, ImageRole.CANDIDATE)]
        if trial.kind == "relative":
            wanted.append((case.source_image, case.source_sha256, ImageRole.SOURCE))
        asked = [phrase for phrase in phrases.values() if phrase is not None]
        for path, sha256, role in wanted:
            entry = images.setdefault(sha256, (path, role, []))
            entry[2].extend(phrase for phrase in asked if phrase not in entry[2])
    work = tuple(
        ImageWork(path=path, sha256=sha256, role=role, phrases=tuple(phrases))
        for sha256, (path, role, phrases) in images.items()
        if phrases
    )
    return DumpPlan(trials=tuple(planned), images=work, not_run=_not_run(variants, entities))


def _not_run(variants: VariantSettings, entities: set[str]) -> tuple[VariantNotRun, ...]:
    result = [
        VariantNotRun(
            variant="translation",
            reason=(
                "a text-only translation needs the configured VLM on a GPU; the dump is "
                "SAM-only (hand-labelled English nouns go in dump.variants.oracle_nouns)"
            ),
        )
    ]
    if not variants.oracle_nouns:
        result.append(VariantNotRun(variant="oracle", reason="dump.variants.oracle_nouns is empty"))
    else:
        missing = sorted(entities - set(variants.oracle_nouns))
        if missing:
            result.append(
                VariantNotRun(
                    variant="oracle",
                    reason=f"no oracle noun for {len(missing)} entity text(s): {missing}",
                )
            )
    if not variants.singular:
        result.append(VariantNotRun(variant="singular", reason="dump.variants.singular is false"))
    if not variants.plural:
        result.append(VariantNotRun(variant="plural", reason="dump.variants.plural is false"))
    return tuple(result)


# --- the forward pass --------------------------------------------------------------------------


def _decode(data: bytes, sha256: str, width: int, height: int) -> Image.Image:
    if hashlib.sha256(data).hexdigest() != sha256:
        raise Sam3AdapterError("invalid_image", "SAM 3 image digest does not match metadata.")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except (OSError, ValueError) as error:
        raise Sam3AdapterError("invalid_image", "SAM 3 image could not be decoded.") from error
    if image.size != (width, height):
        raise Sam3AdapterError("invalid_image", "SAM 3 image dimensions do not match metadata.")
    return image


def _query_record(
    phrase: str,
    processed: Any,
    combined: Any,
    objectness: Any,
    presence: float,
    settings: InferenceSettings,
    width: int,
    height: int,
    torch_module: Any,
) -> QueryRecord:
    """One query's record from the postprocessor's kept candidates and the raw scores.

    ``combined > floor`` is the postprocessor's own comparison (same tensor, same dtype), so it
    selects exactly the candidates it kept; a different count is a malformed output.
    """

    kept = torch_module.nonzero(combined > settings.floor_threshold, as_tuple=True)[0]
    scores = processed["scores"].float().cpu().tolist()
    if len(kept) != len(scores) or len(processed["boxes"]) != len(scores):
        raise Sam3AdapterError(
            "malformed_postprocess_output", "SAM 3 kept candidates differ from the raw scores."
        )
    object_scores = objectness[kept].float().cpu().tolist()
    boxes = processed["boxes"].float().cpu().tolist()
    order = sorted(range(len(scores)), key=lambda index: (-scores[index], index))
    chosen = order[: settings.max_candidates]
    candidates: list[CandidateRecord] = []
    for index in chosen:
        mask = processed["masks"][index].to(torch_module.bool).cpu().numpy()
        if mask.shape != (height, width):
            raise Sam3AdapterError(
                "malformed_postprocess_output", "SAM 3 mask size differs from the image."
            )
        run_mask = encode_array(mask)
        candidates.append(
            CandidateRecord(
                score=float(scores[index]),
                object_score=float(object_scores[index]),
                box=(
                    float(boxes[index][0]),
                    float(boxes[index][1]),
                    float(boxes[index][2]),
                    float(boxes[index][3]),
                ),
                area=run_mask.area,
                rle=RleRecord(size=(height, width), counts=run_mask.counts),
            )
        )
    return QueryRecord(
        phrase=phrase,
        presence=presence,
        raw_count=len(scores),
        truncated=len(scores) > len(chosen),
        candidates=tuple(candidates),
    )


def dump_image(
    adapter: Sam3Adapter,
    work: ImageWork,
    data: bytes,
    width: int,
    height: int,
    settings: InferenceSettings,
    clock: Callable[[], float] = time.monotonic,
) -> ImageRecord:
    """Every candidate above the floor, for each phrase of ``work``, on one image."""

    started = clock()
    image = _decode(data, work.sha256, width, height)

    def run(processor: Any, model: Any, torch_module: Any) -> list[QueryRecord]:
        from image_correction.resources import torch_tf32_scope

        inputs = processor(images=[image], return_tensors="pt")
        if "pixel_values" not in inputs or "original_sizes" not in inputs:
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor omitted required image tensors."
            )
        if sizes_to_tuples(inputs["original_sizes"]) != ((height, width),):
            raise Sam3AdapterError(
                "malformed_processor_output", "SAM 3 processor changed source-size metadata."
            )
        dtype = getattr(torch_module, settings.dtype)
        pixel_values = move_tensor(inputs["pixel_values"], settings.device, dtype)
        records: list[QueryRecord] = []
        with (
            torch_module.inference_mode(),
            torch_tf32_scope(torch_module, settings.allow_tf32),
        ):
            vision = (
                model.get_vision_features(pixel_values=pixel_values)
                if settings.reuse_vision_features
                else None
            )
            for start in range(0, len(work.phrases), settings.max_queries_per_forward):
                chunk = work.phrases[start : start + settings.max_queries_per_forward]
                prompt = processor(
                    text=list(chunk),
                    original_sizes=[[height, width]] * len(chunk),
                    return_tensors="pt",
                )
                if "input_ids" not in prompt:
                    raise Sam3AdapterError(
                        "malformed_processor_output", "SAM 3 processor omitted text tokens."
                    )
                model_inputs = {
                    key: move_tensor(value, settings.device, dtype)
                    for key, value in prompt.items()
                    if key != "original_sizes"
                }
                rows = [0] * len(chunk)
                if vision is not None:
                    outputs = model(
                        vision_embeds=select_vision_rows(vision, rows, torch_module), **model_inputs
                    )
                else:
                    outputs = model(
                        pixel_values=select_tensor_rows(pixel_values, rows, torch_module),
                        **model_inputs,
                    )
                processed = processor.post_process_instance_segmentation(
                    outputs,
                    threshold=settings.floor_threshold,
                    mask_threshold=settings.mask_threshold,
                    target_sizes=[(height, width)] * len(chunk),
                )
                if len(processed) != len(chunk):
                    raise Sam3AdapterError(
                        "malformed_postprocess_output",
                        "SAM 3 postprocessor returned the wrong batch size.",
                    )
                # The postprocessor's own score arithmetic, in the model's dtype.
                objectness = outputs.pred_logits.sigmoid()
                presence = outputs.presence_logits.sigmoid()
                combined = objectness * presence
                for row, phrase in enumerate(chunk):
                    records.append(
                        _query_record(
                            phrase,
                            processed[row],
                            combined[row],
                            objectness[row],
                            float(presence[row].reshape(-1)[0]),
                            settings,
                            width,
                            height,
                            torch_module,
                        )
                    )
        return records

    try:
        queries = adapter.with_runtime(run)
    except TorchPrecisionError as error:  # as process_batch: a typed, fatal adapter code
        raise Sam3AdapterError(error.code, str(error)) from error
    return ImageRecord(
        type="image",
        image_sha256=work.sha256,
        width=width,
        height=height,
        seconds=max(0.0, clock() - started),
        queries=tuple(queries),
    )


# --- the run -----------------------------------------------------------------------------------


def adapter_configs(
    runtime: ResolvedRuntimeSettings, loaded: LoadedProfile
) -> tuple[Sam3AdapterConfig, ...]:
    """One adapter configuration per configured device.

    Built by the route's own ``sam3_adapter_config_from_settings`` (same snapshot, artifact,
    attention backend, TF32 policy and mask threshold); only the device, the dtype under test
    and the floor threshold come from the sweep profile. A CUDA device takes that GPU's budget
    and reserve from ``segmentation.resources`` (B3); a GPU without one is refused, and the CPU
    carries none.
    """

    segmentation = runtime.settings.segmentation
    if segmentation is None or segmentation.deployment_mode != "managed_local":
        raise DumpRunError("the runtime profile has no managed local segmentation service")
    resources = segmentation.resources
    if resources is None:
        raise DumpRunError("the runtime profile has no segmentation resources")
    dump = loaded.profile.dump
    budgets: tuple[tuple[str, int | None, int | None], ...]
    if dump.device == "cpu":
        budgets = (("cpu", None, None),)
    else:
        missing = [gpu for gpu in dump.gpu_ids if gpu not in resources.gpu_vram_budget_bytes]
        if resources.device != "cuda" or missing:
            raise DumpRunError(
                "the SAM 3 configuration is invalid: segmentation.resources has no GPU budget "
                f"for the dump GPUs {missing or list(dump.gpu_ids)}"
            )
        budgets = tuple(
            (f"cuda:{gpu}", resources.gpu_vram_budget_bytes[gpu], resources.gpu_reserve_bytes)
            for gpu in dump.gpu_ids
        )
    try:
        base = sam3_adapter_config_from_settings(runtime)
        return tuple(
            replace(
                base,
                device=device,
                dtype=dump.dtype,
                instance_threshold=dump.floor_threshold,
                vram_budget_bytes=budget,
                vram_reserve_bytes=reserve,
            )
            for device, budget, reserve in budgets
        )
    except (KeyError, ValueError) as error:
        raise DumpRunError(f"the SAM 3 configuration is invalid: {error}") from error


class _Writer:
    """Append-only JSONL writer: every line is flushed, so a crash keeps what was written."""

    def __init__(self, path: Path) -> None:
        self._handle = path.open("xb")
        self._lock = threading.Lock()

    def write(self, record: Any) -> None:
        line = encode_line(record)
        with self._lock:
            self._handle.write(line)
            self._handle.flush()
            os.fsync(self._handle.fileno())

    def close(self) -> None:
        self._handle.close()


def run_dump(
    *,
    paths: ProjectPaths,
    loaded: LoadedProfile,
    count_set: CountVerifierSet,
    report: CountQualificationReport,
    report_sha256: str,
    runtime: ResolvedRuntimeSettings,
    adapter_factory: Callable[[Sam3AdapterConfig], Sam3Adapter] = Sam3Adapter,
    stop: threading.Event | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> DumpOutcome:
    """Plan, verify every image, then count them on the configured devices; write the dump.

    Everything refused before the first line (plan, images, configuration, output path) raises
    ``DumpRunError`` / ``SweepProfileError`` / ``CountQualificationError`` with nothing written.
    """

    profile = loaded.profile
    dump = profile.dump
    segmentation = runtime.settings.segmentation
    block = runtime.settings.count_verification
    if block is None or block.sam is None or segmentation is None:
        raise DumpRunError("the runtime profile does not configure the sam count route")
    max_count = block.sam.max_count
    if dump.max_candidates < max_count + 1:
        raise DumpRunError(
            f"dump.max_candidates must cover the route's max_count + 1 ({max_count + 1})"
        )
    plan = build_plan(count_set, report, dump.variants)
    configs = adapter_configs(runtime, loaded)
    # Every image is hashed and header-checked before any model loads.
    sizes: dict[str, tuple[int, int]] = {}
    for item in plan.images:
        payload = read_image(
            paths,
            item.path,
            item.sha256,
            item.role,
            segmentation.max_image_pixels,
            segmentation.max_image_bytes,
        )
        sizes[item.sha256] = (payload.descriptor.size.width, payload.descriptor.size.height)
    output = resolve_inside(paths, dump.output, DUMP_DIRECTORIES)
    if output.exists():
        raise DumpRunError("the dump output already exists")
    # The adapter refuses to compute in a process that does not own its torch precision
    # baseline (as sam3_worker and the CLI establish it); one policy for every worker.
    try:
        initialize_owned_torch_precision((configs[0].allow_tf32,), PRECISION_ENTRYPOINT)
    except TorchPrecisionError as error:
        raise DumpRunError(f"torch precision ownership was refused: {error}") from error
    output.parent.mkdir(parents=True, exist_ok=True)

    base = configs[0]
    header = DumpHeader(
        type="header",
        schema=DUMP_SCHEMA,
        set_id=count_set.set_id,
        set_sha256=set_digest(count_set),
        source_report=SourceReport(
            path=profile.inputs.source_report.replace("\\", "/"), sha256=report_sha256
        ),
        profile_sha256=loaded.sha256,
        model=DumpModel(
            repository=base.model_repository,
            revision=base.model_revision,
            transformers_version=base.transformers_version,
            dtype=dump.dtype,
            attention_backend=base.attention_backend,
            allow_tf32=base.allow_tf32,
            mask_threshold=base.mask_threshold,
            floor_threshold=dump.floor_threshold,
            devices=tuple(item.device for item in configs),
        ),
        max_count=max_count,
        max_candidates=dump.max_candidates,
        trials=plan.trials,
        variants_not_run=plan.not_run,
        images_planned=len(plan.images),
    )

    cancel = stop if stop is not None else threading.Event()
    halt = threading.Event()  # a worker hit an error no retry fixes
    work_queue: queue.Queue[tuple[ImageWork, bytes] | None] = queue.Queue(maxsize=dump.queue_depth)
    writer = _Writer(output)
    writer.write(header)
    adapters = [adapter_factory(config) for config in configs]
    counters = {"written": 0, "failed": 0, "done": 0}  # done: finished by a worker
    submitted = 0  # images handed to the queue
    counter_lock = threading.Lock()
    fatal: list[str] = []

    def serve(adapter: Sam3Adapter, config: Sam3AdapterConfig) -> None:
        settings = InferenceSettings(
            floor_threshold=dump.floor_threshold,
            mask_threshold=config.mask_threshold,
            max_candidates=dump.max_candidates,
            max_queries_per_forward=dump.max_queries_per_forward,
            device=config.device,
            dtype=config.dtype,
            allow_tf32=config.allow_tf32,
            reuse_vision_features=config.reuse_vision_features,
        )
        while True:
            item = work_queue.get()
            if item is None:
                return
            if halt.is_set() or cancel.is_set():
                continue  # drain without work
            work, data = item
            width, height = sizes[work.sha256]
            code = "dump_failed"
            detail = ""
            for attempt in range(1, dump.max_attempts + 1):
                try:
                    record = dump_image(adapter, work, data, width, height, settings, clock)
                except Sam3AdapterError as error:
                    code, detail = error.code, error_detail(error)
                    if error.code in FATAL_ADAPTER_CODES:
                        with counter_lock:
                            fatal.append(error.code)
                        halt.set()  # the failing image still gets its error line below
                except Exception as error:  # A failed image is an error line, never a crash.
                    code, detail = "dump_failed", error_detail(error)
                else:
                    writer.write(record)
                    with counter_lock:
                        counters["written"] += 1
                        counters["done"] += 1
                    break
                if attempt == dump.max_attempts or halt.is_set():
                    writer.write(
                        ImageErrorRecord(
                            type="image_error",
                            image_sha256=work.sha256,
                            code=code,
                            attempts=attempt,
                            detail=detail,
                        )
                    )
                    with counter_lock:
                        counters["failed"] += 1
                        counters["done"] += 1
                    break

    def worker(adapter: Sam3Adapter, config: Sam3AdapterConfig) -> None:
        try:
            serve(adapter, config)
        except BaseException as error:  # a dead worker must never look like a finished run
            with counter_lock:
                fatal.append(f"{WORKER_CRASHED}: {error_detail(error)}")
            halt.set()
            while work_queue.get() is not None:  # drain until this worker's sentinel
                pass

    def workers_running() -> bool:
        if any(thread.is_alive() for thread in threads):
            return True
        with counter_lock:
            if not fatal:
                fatal.append(WORKER_EXITED)
        halt.set()
        return False

    threads = [
        threading.Thread(target=worker, args=(adapter, config), name=f"sam-dump-{index}")
        for index, (adapter, config) in enumerate(zip(adapters, configs, strict=True))
    ]
    status: FooterStatus = "complete"
    reason: str | None = None
    interrupted = False
    try:
        for thread in threads:
            thread.start()
        deadline = clock() + dump.run_deadline_seconds
        for work in plan.images:
            if cancel.is_set() or halt.is_set() or not workers_running():
                break
            if clock() > deadline:
                status, reason = "incomplete", "run_deadline_seconds passed"
                break
            try:
                data = read_image(
                    paths,
                    work.path,
                    work.sha256,
                    work.role,
                    segmentation.max_image_pixels,
                    segmentation.max_image_bytes,
                ).data
            except CountQualificationError as error:
                writer.write(
                    ImageErrorRecord(
                        type="image_error",
                        image_sha256=work.sha256,
                        code="image_unreadable",
                        attempts=1,
                        detail=error_detail(error),
                    )
                )
                with counter_lock:
                    counters["failed"] += 1
                continue
            while True:
                try:
                    work_queue.put((work, data), timeout=bounded_wait(dump.queue_poll_seconds))
                    submitted += 1
                    break
                except queue.Full:
                    if cancel.is_set() or halt.is_set() or not workers_running():
                        break
    except KeyboardInterrupt:
        cancel.set()
        interrupted = True
    finally:
        for _ in threads:
            while True:
                try:
                    work_queue.put(None, timeout=bounded_wait(dump.queue_poll_seconds))
                    break
                except queue.Full:
                    if not any(thread.is_alive() for thread in threads):
                        break  # nobody is left to take a sentinel
        for thread in threads:
            thread.join()
        if not fatal and not cancel.is_set() and counters["done"] < submitted:
            fatal.append(WORKER_EXITED)  # a worker vanished with images unanswered
        for adapter in adapters:
            adapter.unload()
        if fatal:
            status, reason = "failed", fatal[0]
        elif cancel.is_set():
            status, reason = "cancelled", "cancelled"
        elif status == "complete" and counters["failed"]:
            status, reason = "incomplete", "some images failed"
        try:
            writer.write(
                FooterRecord(
                    type="footer",
                    status=status,
                    images_written=counters["written"],
                    images_failed=counters["failed"],
                    reason=reason,
                )
            )
        finally:
            writer.close()
    if interrupted:
        raise KeyboardInterrupt
    return DumpOutcome(
        status=status,
        images_written=counters["written"],
        images_failed=counters["failed"],
        reason=reason,
        output=output,
    )


__all__ = [
    "FATAL_ADAPTER_CODES",
    "WORKER_CRASHED",
    "WORKER_EXITED",
    "DumpOutcome",
    "DumpPlan",
    "DumpRunError",
    "ImageWork",
    "InferenceSettings",
    "adapter_configs",
    "build_plan",
    "dump_image",
    "load_source_report",
    "run_dump",
]
