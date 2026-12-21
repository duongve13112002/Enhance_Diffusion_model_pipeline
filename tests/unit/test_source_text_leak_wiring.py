"""R-262 phase two: source-text attribution wired into the candidate leak check.

Labelled doubles only (scripted OCR responses, synthetic pixels, scripted corrector); nothing here
is a live read, model or provider call. Fail-closed invariant: a reference-text match in a typed
``input_image`` edit is excused only when every matching reader proves it is the adopted source's
own unchanged occurrence under a scope rebuilt from the current job; a new, extra, moved or
changed occurrence stays a leak, anything unproven is unavailable, and every other flow keeps the
unchanged matcher.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image, ImageDraw

from image_correction import generation_pipeline_runtime as runtime_module
from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.generation_acceptance import (
    CANDIDATE_REFERENCE_TEXT_LEAK,
    SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE,
    SOURCE_TEXT_PRESERVED,
    CandidateLeakEvidence,
    GenerationCandidate,
    SourceTextEvidence,
    check_image_candidate_leak,
    leak_roster_sha256,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    GenerationPipelineService,
    GenerationSubmission,
    PlanOutcome,
    RequestImage,
    StageContext,
)
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.ocr_contracts import OcrImageResult, OcrLine, OcrResponse, OcrSize
from image_correction.source_text_attribution import SourceTextScope
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    build_store,
    make_service,
    resolved_submission,
)
from tests.unit.test_candidate_leak_check import (
    ScriptedOcrReader,
    _acceptance_settings,
    _after_gen_settings,
    _ForwardingLeakStages,
    _leak_settings,
    _ScriptedCorrector,
)
from tests.unit.test_generation_batch_e1_pipeline import edit_settings
from tests.unit.test_generation_pipeline_runtime import stages as runtime_stages

pytestmark = pytest.mark.usefixtures("no_network")

PROMPT, LEDGER = tags_ledger()
JOB = "job-src-1"
SIZE = (64, 32)
Box = tuple[int, int, int, int]
FIRST: Box = (2, 2, 30, 10)
SECOND: Box = (34, 2, 62, 10)
THIRD: Box = (2, 14, 30, 22)
ELSEWHERE: Box = (34, 22, 62, 30)
Color = str | tuple[int, int, int]


def caption() -> str:
    return "Shared Studio Caption"


def unicode_caption() -> str:
    return "Ảnh Xưởng Phố Cổ Hà Nội"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pixels(patches: Sequence[tuple[Box, Color]] = (), *, size: tuple[int, int] = SIZE) -> bytes:
    """Synthetic image: white canvas with filled rectangles standing in for printed text."""

    output = io.BytesIO()
    with Image.new("RGB", size, "white") as canvas:
        draw = ImageDraw.Draw(canvas)
        for box, color in patches:
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)
        canvas.save(output, format="PNG")
    return output.getvalue()


def payload(data: bytes, role: ImageRole = ImageRole.CANDIDATE) -> ImagePayload:
    with Image.open(io.BytesIO(data)) as opened:
        width, height = opened.size
    return build_image_payload(
        data,
        media="image/png",
        image_id="candidate-0" if role is ImageRole.CANDIDATE else "reference-0",
        role=role,
        max_image_pixels=width * height,
    )


def candidate(data: bytes) -> GenerationCandidate:
    return GenerationCandidate(index=0, seed=None, image=payload(data), expected_sha256=sha(data))


def boxed(
    lines: Sequence[tuple[str, Box | None]],
    *,
    reader: str = "surya",
    model: str = "surya-model",
    size: tuple[int, int] = SIZE,
) -> OcrResponse:
    text = "\n".join(value for value, _box in lines)
    return OcrResponse.model_validate(
        {
            "schema": "ocr-v1",
            "model": model,
            "reader": reader,
            "identity_sha256": "d" * 64,
            "results": (
                OcrImageResult(
                    index=0,
                    image_size=OcrSize(width=size[0], height=size[1]),
                    reader_input_size=OcrSize(width=size[0], height=size[1]),
                    coordinate_frame="stored_pixels",
                    text=text,
                    plain_text=text,
                    lines=tuple(
                        OcrLine(
                            text=value, plain_text=value, confidence=0.99, box=box, polygon=None
                        )
                        for value, box in lines
                    ),
                    complete=True,
                    truncated=False,
                    malformed_rows=0,
                ),
            ),
        }
    )


# RGB tuples, not colour names: a module-level word literal would read as a language table.
REFERENCE = pixels(((FIRST, (0, 0, 128)),), size=(32, 16))
REFERENCE_SHA = sha(REFERENCE)
REF_PAYLOAD = payload(REFERENCE, ImageRole.REFERENCE)
SOURCE = pixels(((FIRST, (0, 0, 0)),))


def scope_for(
    source: bytes,
    *,
    job_id: str = JOB,
    extra: Sequence[ImagePayload] = (REF_PAYLOAD,),
    concepts: Sequence[RetrievedConcept] = (),
    ledger_sha256: str = LEDGER.sha256,
) -> SourceTextScope:
    return SourceTextScope(
        job_id=job_id,
        original_sha256=sha(b"declared original upload"),
        prepared_sha256=sha(source),
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        ledger_sha256=ledger_sha256,
        reference_roster_sha256=leak_roster_sha256((), extra, concepts),
    )


async def check(
    image: bytes,
    reader: Any,
    evidence: SourceTextEvidence | None,
    *,
    job_id: str = JOB,
    cache: dict[str, tuple[str, ...]] | None = None,
    extra: Sequence[ImagePayload] = (REF_PAYLOAD,),
    concepts: Sequence[RetrievedConcept] = (),
    min_span_bytes: int = 10,
    readers: Sequence[Any] | None = None,
) -> CandidateLeakEvidence:
    return await check_image_candidate_leak(
        candidate=candidate(image),
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        extra_reference_images=extra,
        reference_concepts=concepts,
        settings=_leak_settings(min_span_bytes=min_span_bytes),
        readers=(reader,) if readers is None else tuple(readers),
        job_id=job_id,
        reference_ocr_cache={} if cache is None else cache,
        source_text=evidence,
        ledger_sha256=LEDGER.sha256,
    )


def reader_for(edited: bytes, edited_lines: Sequence[tuple[str, Box | None]]) -> ScriptedOcrReader:
    return ScriptedOcrReader(
        "surya",
        {
            sha(SOURCE): boxed(((caption(), FIRST),)),
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(edited): boxed(edited_lines),
        },
    )


async def initial_then(
    edited: bytes, edited_lines: Sequence[tuple[str, Box | None]]
) -> tuple[CandidateLeakEvidence, CandidateLeakEvidence, ScriptedOcrReader, SourceTextEvidence]:
    reader = reader_for(edited, edited_lines)
    evidence = SourceTextEvidence(scope_for(SOURCE))
    cache: dict[str, tuple[str, ...]] = {}
    first = await check(SOURCE, reader, evidence, cache=cache)
    second = await check(edited, reader, evidence, cache=cache)
    return first, second, reader, evidence


# --- unit: the leak check consumes the helper -------------------------------------------------


@pytest.mark.asyncio
async def test_unchanged_original_is_preserved_and_captures_the_baseline_from_the_same_read() -> (
    None
):
    reader = reader_for(SOURCE, ((caption(), FIRST),))
    evidence = SourceTextEvidence(scope_for(SOURCE))
    result = await check(SOURCE, reader, evidence)
    assert (result.status, result.reason) == ("passed", SOURCE_TEXT_PRESERVED)
    assert evidence.baseline is not None and evidence.baseline.scope == evidence.scope
    # One read of the source and one of the reference: the baseline added no call.
    assert reader.calls == [sha(SOURCE), REFERENCE_SHA]
    assert caption() not in repr(evidence) and caption() not in repr(result)


@pytest.mark.asyncio
async def test_edit_elsewhere_keeps_the_source_caption_and_adds_no_ocr_call() -> None:
    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    first, second, reader, _ = await initial_then(edited, ((caption(), FIRST),))
    assert first.reason == SOURCE_TEXT_PRESERVED
    assert (second.status, second.reason) == ("passed", SOURCE_TEXT_PRESERVED)
    assert reader.calls == [sha(SOURCE), REFERENCE_SHA, sha(edited)]


@pytest.mark.parametrize(
    ("patches", "lines"),
    [
        pytest.param(((SECOND, "black"),), ((caption(), SECOND),), id="moved"),
        pytest.param(
            ((FIRST, "black"), (SECOND, "black")),
            ((caption(), FIRST), (caption(), SECOND)),
            id="duplicate",
        ),
        pytest.param(
            ((FIRST, "black"), (THIRD, "black")),
            ((caption(), FIRST), (caption() + " Copy", THIRD)),
            id="extra-occurrence",
        ),
        pytest.param(((FIRST, "red"),), ((caption() + " Two", FIRST),), id="modified"),
    ],
)
@pytest.mark.asyncio
async def test_new_moved_duplicate_or_modified_text_is_still_a_leak(
    patches: tuple[tuple[Box, str], ...], lines: tuple[tuple[str, Box], ...]
) -> None:
    _first, second, _reader, _ = await initial_then(pixels(patches), lines)
    assert (second.status, second.reason) == ("leak_detected", CANDIDATE_REFERENCE_TEXT_LEAK)


@pytest.mark.parametrize(
    ("patches", "lines", "size"),
    [
        pytest.param(((FIRST, "red"),), ((caption(), FIRST),), SIZE, id="changed-pixels-same-text"),
        pytest.param(
            ((FIRST, "black"), (ELSEWHERE, "green")),
            ((caption(), None),),
            SIZE,
            id="missing-geometry",
        ),
        pytest.param(((FIRST, "black"),), ((caption(), FIRST),), (60, 32), id="cropped"),
        pytest.param(((FIRST, "black"),), ((caption(), FIRST),), (128, 64), id="resized"),
    ],
)
@pytest.mark.asyncio
async def test_unproven_correspondence_is_unavailable_never_a_pass(
    patches: tuple[tuple[Box, str], ...],
    lines: tuple[tuple[str, Box | None], ...],
    size: tuple[int, int],
) -> None:
    edited = pixels(patches, size=size)
    reader = ScriptedOcrReader(
        "surya",
        {
            sha(SOURCE): boxed(((caption(), FIRST),)),
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(edited): boxed(lines, size=size),
        },
    )
    evidence = SourceTextEvidence(scope_for(SOURCE))
    cache: dict[str, tuple[str, ...]] = {}
    await check(SOURCE, reader, evidence, cache=cache)
    result = await check(edited, reader, evidence, cache=cache)
    assert (result.status, result.reason) == ("unavailable", SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE)


@pytest.mark.asyncio
async def test_multiline_and_unicode_source_text_is_attributed_per_occurrence() -> None:
    lines = (("Shared Studio", FIRST), ("Caption", THIRD))
    source = pixels(((FIRST, "black"), (THIRD, "black")))
    edited_same = pixels(((FIRST, "black"), (THIRD, "black"), (ELSEWHERE, "green")))
    edited_copy = pixels(((FIRST, "black"), (THIRD, "black"), (SECOND, "black")))
    reader = ScriptedOcrReader(
        "surya",
        {
            sha(source): boxed(lines),
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(edited_same): boxed(lines),
            sha(edited_copy): boxed((*lines, (caption(), SECOND))),
        },
    )
    evidence = SourceTextEvidence(scope_for(source))
    cache: dict[str, tuple[str, ...]] = {}
    assert (await check(source, reader, evidence, cache=cache)).reason == SOURCE_TEXT_PRESERVED
    kept = await check(edited_same, reader, evidence, cache=cache)
    assert (kept.status, kept.reason) == ("passed", SOURCE_TEXT_PRESERVED)
    copied = await check(edited_copy, reader, evidence, cache=cache)
    assert copied.status == "leak_detected"

    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    moved = pixels(((SECOND, "black"),))
    unicode_reader = ScriptedOcrReader(
        "surya",
        {
            sha(SOURCE): boxed(((unicode_caption(), FIRST),)),
            REFERENCE_SHA: boxed(((unicode_caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(edited): boxed(((unicode_caption(), FIRST),)),
            sha(moved): boxed(((unicode_caption(), SECOND),)),
        },
    )
    unicode_evidence = SourceTextEvidence(scope_for(SOURCE))
    unicode_cache: dict[str, tuple[str, ...]] = {}
    await check(SOURCE, unicode_reader, unicode_evidence, cache=unicode_cache)
    assert (await check(edited, unicode_reader, unicode_evidence, cache=unicode_cache)).reason == (
        SOURCE_TEXT_PRESERVED
    )
    assert (await check(moved, unicode_reader, unicode_evidence, cache=unicode_cache)).status == (
        "leak_detected"
    )


@pytest.mark.parametrize("swap", ["job", "roster", "source", "reader-model", "concepts"])
@pytest.mark.asyncio
async def test_swapped_or_stale_binding_never_reuses_the_baseline(swap: str) -> None:
    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    reader = reader_for(edited, ((caption(), FIRST),))
    evidence = SourceTextEvidence(scope_for(SOURCE))
    cache: dict[str, tuple[str, ...]] = {}
    await check(SOURCE, reader, evidence, cache=cache)
    assert evidence.baseline is not None
    kwargs: dict[str, Any] = {"cache": cache}
    if swap == "job":
        kwargs["job_id"] = "job-src-2"
    elif swap == "roster":
        other = payload(pixels(((SECOND, "navy"),), size=(32, 16)), ImageRole.REFERENCE)
        reader = ScriptedOcrReader(
            "surya",
            {
                sha(edited): boxed(((caption(), FIRST),)),
                other.descriptor.sha256: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            },
        )
        kwargs["extra"] = (other,)
    elif swap == "source":
        # A baseline from another adopted source never covers this job's scope.
        evidence = SourceTextEvidence(scope_for(pixels(((THIRD, "black"),))), evidence.baseline)
    elif swap == "reader-model":
        reader = ScriptedOcrReader(
            "surya", {sha(edited): boxed(((caption(), FIRST),), model="surya-other-model")}
        )
    else:
        kwargs["concepts"] = (RetrievedConcept("cpt_1", "Thing", "unrelated description"),)
    result = await check(edited, reader, evidence, **kwargs)
    assert (result.status, result.reason) == ("unavailable", SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE)


@pytest.mark.asyncio
async def test_wrong_job_neither_captures_nor_excuses_the_source_bytes() -> None:
    reader = reader_for(SOURCE, ((caption(), FIRST),))
    evidence = SourceTextEvidence(scope_for(SOURCE))
    result = await check(SOURCE, reader, evidence, job_id="job-other")
    assert result.reason == SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE
    assert evidence.baseline is None


@pytest.mark.asyncio
async def test_stale_candidate_bytes_are_refused_before_any_read() -> None:
    reader = reader_for(SOURCE, ((caption(), FIRST),))
    stale = GenerationCandidate(
        index=0, seed=None, image=payload(SOURCE), expected_sha256=sha(b"other")
    )
    with pytest.raises(Exception, match="candidate_bytes_changed"):
        await check_image_candidate_leak(
            candidate=stale,
            original_prompt=PROMPT,
            original_prompt_sha256=LEDGER.original_prompt_sha256,
            extra_reference_images=(REF_PAYLOAD,),
            settings=_leak_settings(min_span_bytes=10),
            readers=(reader,),
            job_id=JOB,
            source_text=SourceTextEvidence(scope_for(SOURCE)),
            ledger_sha256=LEDGER.sha256,
        )
    assert reader.calls == []


@pytest.mark.asyncio
async def test_missing_baseline_as_after_a_restart_is_unavailable_not_a_pass() -> None:
    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    reader = reader_for(edited, ((caption(), FIRST),))
    result = await check(edited, reader, SourceTextEvidence(scope_for(SOURCE)))
    assert (result.status, result.reason) == ("unavailable", SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE)
    plain = pixels(((ELSEWHERE, "green"),))
    clean = await check(plain, reader_for(plain, ()), SourceTextEvidence(scope_for(SOURCE)))
    assert (clean.status, clean.reason) == ("passed", "no_reference_text_leak")


@pytest.mark.asyncio
async def test_a_proved_new_copy_wins_over_another_readers_unresolved_match() -> None:
    edited = pixels(((FIRST, "black"), (SECOND, "black")))
    first = ScriptedOcrReader(
        "surya",
        {
            sha(SOURCE): boxed(((caption(), FIRST),)),
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(edited): boxed(((caption(), FIRST), (caption(), SECOND))),
        },
    )
    second = ScriptedOcrReader(
        "paddle",
        {
            sha(SOURCE): boxed(((caption(), FIRST),), reader="paddle", model="paddle-model"),
            REFERENCE_SHA: boxed(((caption(), None),), reader="paddle", model="paddle-model"),
            sha(edited): boxed(((caption(), None),), reader="paddle", model="paddle-model"),
        },
    )
    evidence = SourceTextEvidence(scope_for(SOURCE))
    cache: dict[str, tuple[str, ...]] = {}
    await check(SOURCE, first, evidence, cache=cache, readers=(first, second))
    assert evidence.baseline is not None and len(evidence.baseline.readers) == 2
    result = await check(edited, first, evidence, cache=cache, readers=(first, second))
    assert result.status == "leak_detected"


@pytest.mark.asyncio
async def test_ordinary_control_without_source_text_keeps_every_match_a_leak() -> None:
    reader = reader_for(SOURCE, ((caption(), FIRST),))
    result = await check(SOURCE, reader, None)
    assert (result.status, result.reason) == ("leak_detected", CANDIDATE_REFERENCE_TEXT_LEAK)


@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    x=st.integers(min_value=0, max_value=34),
    y=st.integers(min_value=12, max_value=22),
    copy=st.booleans(),
)
@pytest.mark.asyncio
async def test_property_a_change_outside_the_caption_never_inherits_or_loses_it(
    x: int, y: int, copy: bool
) -> None:
    """Any patch below the caption: as a copy of it a leak, as plain pixels a kept caption."""

    patch: Box = (x, y, x + 28, y + 8)
    edited = pixels(((FIRST, "black"), (patch, "black" if copy else "green")))
    lines = ((caption(), FIRST), (caption(), patch)) if copy else ((caption(), FIRST),)
    _first, second, _reader, _ = await initial_then(edited, lines)
    if copy:
        assert second.status == "leak_detected"
    else:
        assert (second.status, second.reason) == ("passed", SOURCE_TEXT_PRESERVED)


def test_source_text_scope_exists_only_for_the_typed_input_image_candidate() -> None:
    """Labelled double runs: generation, reference canvas and a swapped candidate get no scope."""

    prepared = SimpleNamespace(sha256=sha(SOURCE))
    declared = RequestImage(sha(b"declared upload"), "image/png")

    def run(input_image: Any, candidates: Sequence[str]) -> Any:
        return SimpleNamespace(
            job_id=JOB,
            submission=SimpleNamespace(input_image=input_image),
            planning_source=prepared if input_image is not None else None,
            candidates=[SimpleNamespace(sha256=item) for item in candidates],
            extra_reference_images=(REF_PAYLOAD,),
            reference_concepts=(),
        )

    build = GenerationPipelineService._source_text_scope
    kwargs: dict[str, Any] = {
        "ledger_sha256": LEDGER.sha256,
        "original_prompt_sha256": LEDGER.original_prompt_sha256,
        "references": (),
    }
    assert build(run(declared, [sha(SOURCE)]), **kwargs) == scope_for(SOURCE).__class__(
        job_id=JOB,
        original_sha256=declared.sha256,
        prepared_sha256=sha(SOURCE),
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        ledger_sha256=LEDGER.sha256,
        reference_roster_sha256=leak_roster_sha256((), (REF_PAYLOAD,), ()),
    )
    assert build(run(None, [sha(SOURCE)]), **kwargs) is None  # generation or canvas
    assert build(run(declared, [sha(b"other")]), **kwargs) is None
    assert build(run(declared, [sha(SOURCE), sha(SOURCE)]), **kwargs) is None


@pytest.mark.asyncio
async def test_production_accept_forwards_the_stage_context_source_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Labelled capture double for the acceptance driver; the production stage is real."""

    seen: dict[str, Any] = {}

    async def capture(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return "accepted"

    monkeypatch.setattr(runtime_module, "accept_generation_candidates", capture)
    built, _text, _reference = runtime_stages()
    evidence = SourceTextEvidence(scope_for(SOURCE))
    context = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT, None, 1, GENERATOR, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
        source_text=evidence,
    )
    result = await built.accept(
        context,
        PlanOutcome(LEDGER, None, "local", "qwen"),
        candidates=(candidate(SOURCE),),
        references=(),
        cap_reasons=(),
    )
    assert result == "accepted"
    assert seen["source_text"] is evidence
    assert (
        await built.accept(
            replace(context, source_text=None),
            PlanOutcome(LEDGER, None, "local", "qwen"),
            candidates=(candidate(SOURCE),),
            references=(),
            cap_reasons=(),
        )
        == "accepted"
    )
    assert seen["source_text"] is None


# --- service: initial acceptance, corrected/offered delivery and controls --------------------


class _RecordingLeakStages(_ForwardingLeakStages):
    """Forwarding stages that also record the source-text evidence each accept received."""

    def __init__(self, *args: Any, drop_source_text: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.seen_source_text: list[Any] = []
        self._drop = drop_source_text

    async def accept(
        self,
        context: Any,
        plan: Any,
        *,
        candidates: tuple[GenerationCandidate, ...],
        references: tuple[Any, ...],
        cap_reasons: tuple[str, ...],
    ) -> Any:
        self.seen_source_text.append(context.source_text)
        if self._drop:
            # Models a restored run: acceptance never saw this job's source evidence.
            context = replace(context, source_text=None)
        return await super().accept(
            context, plan, candidates=candidates, references=references, cap_reasons=cap_reasons
        )


def _edit_service(
    tmp_path: Path, reader: ScriptedOcrReader, corrector: Any, **stage_kwargs: Any
) -> tuple[GenerationPipelineService, _RecordingLeakStages]:
    base = edit_settings()
    settings = base.model_copy(
        update={
            "acceptance": _acceptance_settings(
                mode="ocr",
                min_span_bytes=10,
                check_reference_image_text=True,
                check_reference_descriptions=True,
                timeout_seconds=10.0,
            )
        }
    )
    stages = _RecordingLeakStages(settings, leak_readers=(reader,), **stage_kwargs)
    stages.reference_family = "qwen_image"
    service, stages_out, _ = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    assert stages_out is stages
    return service, stages


async def _run_edit(
    tmp_path: Path, edited: bytes, edited_lines: Sequence[tuple[str, Box | None]], **kwargs: Any
) -> tuple[Any, _RecordingLeakStages, ScriptedOcrReader]:
    reader = reader_for(edited, edited_lines)
    corrector = _ScriptedCorrector(
        corrected_bytes=edited,
        passed=True,
        delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
    )
    service, stages = _edit_service(tmp_path, reader, corrector, **kwargs)
    try:
        job, created = await service.submit(
            actor_id="actor-1",
            idempotency_key="edit-1",
            submission=GenerationSubmission(
                PROMPT,
                input_image=RequestImage(sha(SOURCE), "image/png"),
                user_references=(RequestImage(REFERENCE_SHA, "image/png", label="style"),),
            ),
            images=(SOURCE, REFERENCE),
        )
        assert created
        await service.wait_idle()
        ended = await service.get("actor-1", job.job_id)
    finally:
        await service.aclose()
    return ended, stages, reader


@pytest.mark.asyncio
async def test_service_edit_elsewhere_delivers_the_correction_with_the_source_caption(
    tmp_path: Path,
) -> None:
    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    ended, stages, reader = await _run_edit(tmp_path, edited, ((caption(), FIRST),))
    (held,) = stages.seen_source_text
    assert isinstance(held, SourceTextEvidence) and held.scope.prepared_sha256 == sha(SOURCE)
    assert ended.record["ranking"][0]["candidate_leak"]["reason"] == SOURCE_TEXT_PRESERVED
    assert ended.record["corrected_candidate_leak"] == {
        "status": "passed",
        "reason": SOURCE_TEXT_PRESERVED,
        "candidate_sha256": sha(edited),
    }
    assert ended.state is GenerationJobState.COMPLETED, ended.record
    assert ended.record["deliverable"]["kind"] == "correction"
    # Source, reference and corrected image: one read each, no second source read.
    assert reader.calls == [sha(SOURCE), REFERENCE_SHA, sha(edited)]
    assert caption() not in str(ended.record)


@pytest.mark.asyncio
async def test_service_duplicated_caption_in_the_correction_is_a_leak(tmp_path: Path) -> None:
    edited = pixels(((FIRST, "black"), (SECOND, "black")))
    ended, _stages, _reader = await _run_edit(
        tmp_path, edited, ((caption(), FIRST), (caption(), SECOND))
    )
    assert ended.state is GenerationJobState.NOT_COMPLETED
    assert ended.reason_code == CANDIDATE_REFERENCE_TEXT_LEAK
    assert ended.record["corrected_candidate_leak"]["status"] == "leak_detected"
    assert ended.record["deliverable"]["kind"] == "generation"


@pytest.mark.asyncio
async def test_service_without_the_held_baseline_never_passes_the_correction(
    tmp_path: Path,
) -> None:
    edited = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    ended, _stages, _reader = await _run_edit(
        tmp_path, edited, ((caption(), FIRST),), drop_source_text=True
    )
    assert ended.record["corrected_candidate_leak"]["reason"] == (
        SOURCE_TEXT_ATTRIBUTION_UNAVAILABLE
    )
    assert ended.state is not GenerationJobState.COMPLETED
    assert ended.record["deliverable"]["kind"] == "generation"


@pytest.mark.asyncio
async def test_generate_then_edit_control_never_acquires_the_source_exemption(
    tmp_path: Path,
) -> None:
    """The generated candidate already carries the caption; its correction keeps it unchanged.

    Ordinary generation and generate-then-edit get no source evidence, so the unchanged matcher
    still reports both images as leaks."""

    corrected = pixels(((FIRST, "black"), (ELSEWHERE, "green")))
    reader = ScriptedOcrReader(
        "surya",
        {
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            sha(corrected): boxed(((caption(), FIRST),)),
        },
    )
    settings = _after_gen_settings(correct_when="always")
    stages = _RecordingLeakStages(settings, leak_readers=(reader,))
    corrector = _ScriptedCorrector(
        corrected_bytes=corrected,
        passed=True,
        delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
    )
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=corrector,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )
    try:
        job, _ = await service.submit(
            actor_id="actor-1",
            idempotency_key="gen-then-edit",
            submission=GenerationSubmission(
                prompt=PROMPT,
                n=1,
                seed=0,
                user_references=(RequestImage(REFERENCE_SHA, "image/png", label="style"),),
            ),
            images=(REFERENCE,),
        )
        await service.wait_idle()
        ended = await service.get("actor-1", job.job_id)
    finally:
        await service.aclose()
    assert stages.seen_source_text == [None]
    assert ended.record["corrected_candidate_leak"]["status"] == "leak_detected"
    assert ended.reason_code == CANDIDATE_REFERENCE_TEXT_LEAK
