"""Synthetic OCR and pixels exercise source-occurrence proof without invoking a reader."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image, ImageDraw

from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.merged_reference_leak import reference_match_lines
from image_correction.ocr_contracts import (
    OcrImageResult,
    OcrLine,
    OcrModelObservation,
    OcrResponse,
    OcrSize,
)
from image_correction.source_text_attribution import (
    Attribution,
    Box,
    CandidateReaderProof,
    SourceTextScope,
    attribute_reference_matches,
    candidate_reader_proof,
    source_text_baseline,
)

SIZE = (64, 32)
FIRST: Box = (2, 2, 26, 10)
SECOND: Box = (34, 2, 58, 10)
THIRD: Box = (2, 14, 26, 22)
OUTSIDE: Box = (34, 24, 58, 30)
CAPTION = "Shared Studio Caption"
SPLIT_CAPTION = ("Shared Studio", "Caption")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canvas(
    patches: Sequence[tuple[Box, str]] = (),
    *,
    orientation: int = 1,
    transparent: bool = False,
    size: tuple[int, int] = SIZE,
    role: ImageRole = ImageRole.CANDIDATE,
) -> ImagePayload:
    """Synthetic pixels alone, with the OCR outputs supplied separately as labelled fixtures."""
    output = io.BytesIO()
    with Image.new("RGBA" if transparent else "RGB", size, "white") as image:
        draw = ImageDraw.Draw(image)
        for box, color in patches:
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)
        exif = image.getexif()
        exif[274] = orientation
        image.save(output, format="PNG", exif=exif)
    return build_image_payload(
        output.getvalue(),
        media="image/png",
        image_id="candidate-test",
        role=role,
        max_image_pixels=size[0] * size[1],
    )


def response(
    image: ImagePayload,
    lines: Sequence[tuple[str, Box | None]],
    *,
    reader: str = "surya",
    model: str = "test-model",
    service_identity: str = "a" * 64,
    observed_model: str | None = None,
    observed_sha256: str | None = None,
    frame: str = "stored_pixels",
    size: tuple[int, int] = SIZE,
    reader_size: tuple[int, int] = SIZE,
    complete: bool = True,
    truncated: bool = False,
    malformed_rows: int = 0,
) -> OcrResponse:
    text = "\n".join(value for value, _box in lines)
    observation = (
        None
        if observed_model is None
        else OcrModelObservation(
            status="matched",
            model=observed_model,
            source_sha256=observed_sha256 or image.descriptor.sha256,
        )
    )
    return OcrResponse.model_validate(
        {
            "schema": "ocr-v1" if observation is None else "ocr-v2",
            "reader": reader,
            "model": model,
            "identity_sha256": service_identity,
            "results": (
                OcrImageResult.model_validate(
                    {
                        "index": 0,
                        "image_size": OcrSize(width=size[0], height=size[1]),
                        "reader_input_size": OcrSize(width=reader_size[0], height=reader_size[1]),
                        "coordinate_frame": frame,
                        "text": text,
                        "plain_text": text,
                        "lines": tuple(
                            OcrLine(
                                text=value, plain_text=value, confidence=None, box=box, polygon=None
                            )
                            for value, box in lines
                        ),
                        "complete": complete,
                        "truncated": truncated,
                        "malformed_rows": malformed_rows,
                        "observation": observation,
                    }
                ),
            ),
        }
    )


def proof(
    image: ImagePayload, lines: Sequence[tuple[str, Box | None]], **kwargs: Any
) -> CandidateReaderProof:
    reply = response(image, lines, **kwargs)
    result = candidate_reader_proof(image, reply.reader, reply)
    assert result is not None
    return result


def scope(image: ImagePayload) -> SourceTextScope:
    return SourceTextScope(
        job_id="job-1",
        original_sha256=digest(b"original input"),
        prepared_sha256=image.descriptor.sha256,
        original_prompt_sha256=digest(b"user request"),
        ledger_sha256=digest(b"ledger"),
        reference_roster_sha256=digest(b"reference roster"),
    )


def matches(
    reading: CandidateReaderProof, references: Sequence[str] = (CAPTION,), span: int = 8
) -> frozenset[tuple[int, int]] | None:
    return reference_match_lines(
        reading.lines, original="", shown=(), image_texts=references, min_span_bytes=span
    )


def classify(
    source: ImagePayload,
    source_lines: Sequence[tuple[str, Box | None]],
    candidate: ImagePayload,
    candidate_lines: Sequence[tuple[str, Box | None]],
    *,
    references: Sequence[str] = (CAPTION,),
    span: int = 8,
) -> Attribution:
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (proof(source, source_lines),))
    reading = proof(candidate, candidate_lines)
    assert baseline is not None
    return attribute_reference_matches(
        matches(reading, references, span),
        scope=bound,
        baseline=baseline,
        candidate=candidate,
        reader=reading,
    )


def test_exact_adopted_source_is_unchanged_even_without_line_boxes() -> None:
    source = canvas(((FIRST, "black"),))
    reading = proof(source, ((CAPTION, None),))
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (reading,))
    assert baseline is not None
    assert reading.boxes is None
    assert CAPTION not in repr(baseline) and CAPTION not in repr(reading)
    for occurrence in (matches(reading), None):
        assert (
            attribute_reference_matches(
                occurrence, scope=bound, baseline=baseline, candidate=source, reader=reading
            )
            == "existing"
        )


def test_no_match_needs_no_baseline() -> None:
    source = canvas()
    assert (
        attribute_reference_matches(
            frozenset(), scope=scope(source), baseline=None, candidate=source, reader=None
        )
        == "no_match"
    )


def test_invalid_source_scope_is_refused() -> None:
    bound = scope(canvas())
    with pytest.raises(ValueError, match="scope invalid"):
        replace(bound, job_id="")
    for name in (
        "original_sha256",
        "prepared_sha256",
        "original_prompt_sha256",
        "ledger_sha256",
        "reference_roster_sha256",
    ):
        with pytest.raises(ValueError, match="scope invalid"):
            replace(bound, **{name: "not-a-digest"})


@pytest.mark.parametrize(
    ("source_patches", "source_lines", "candidate_patches", "candidate_lines", "expected"),
    [
        # An edit elsewhere preserves the exact existing caption.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((FIRST, "black"), (OUTSIDE, "red")),
            ((CAPTION, FIRST),),
            "existing",
        ),
        # New caption where the source had no text.
        ((), (), ((FIRST, "black"),), ((CAPTION, FIRST),), "new"),
        # A second copy cannot borrow the existing occurrence's proof.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((FIRST, "black"), (SECOND, "black")),
            ((CAPTION, FIRST), (CAPTION, SECOND)),
            "new",
        ),
        # A moved copy is new at its destination.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((SECOND, "black"),),
            ((CAPTION, SECOND),),
            "new",
        ),
        # Genuine text change in the same region is an introduced matching occurrence.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((FIRST, "red"),),
            ((CAPTION + " New", FIRST),),
            "new",
        ),
        # Same text and box with changed pixels cannot be proved unchanged.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((FIRST, "red"),),
            ((CAPTION, FIRST),),
            "unavailable",
        ),
        # Contradictory OCR output over unchanged pixels is unresolved.
        (
            ((FIRST, "black"),),
            (("Other", FIRST),),
            ((FIRST, "black"), (OUTSIDE, "red")),
            ((CAPTION, FIRST),),
            "unavailable",
        ),
        # Same whole line repeated at distinct positions is existing only with both proofs.
        (
            ((FIRST, "black"), (SECOND, "black")),
            ((CAPTION, FIRST), (CAPTION, SECOND)),
            ((FIRST, "black"), (SECOND, "black"), (OUTSIDE, "red")),
            ((CAPTION, FIRST), (CAPTION, SECOND)),
            "existing",
        ),
        # Duplicate or overlapping rows at one box cannot assert unique occurrences.
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST),),
            ((FIRST, "black"), (OUTSIDE, "red")),
            ((CAPTION, FIRST), (CAPTION, FIRST)),
            "unavailable",
        ),
        (
            ((FIRST, "black"),),
            ((CAPTION, FIRST), (CAPTION, FIRST)),
            ((FIRST, "black"), (OUTSIDE, "red")),
            ((CAPTION, FIRST),),
            "unavailable",
        ),
    ],
)
def test_occurrence_attribution_uses_local_source_proof(
    source_patches: Sequence[tuple[Box, str]],
    source_lines: Sequence[tuple[str, Box | None]],
    candidate_patches: Sequence[tuple[Box, str]],
    candidate_lines: Sequence[tuple[str, Box | None]],
    expected: Attribution,
) -> None:
    assert (
        classify(canvas(source_patches), source_lines, canvas(candidate_patches), candidate_lines)
        == expected
    )


def test_nfc_equivalent_line_preserved_but_fold_only_is_not_proof() -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    source_text = "Café Studio"
    assert (
        classify(
            source,
            ((source_text, FIRST),),
            candidate,
            (("Cafe\u0301 Studio", FIRST),),
            references=(source_text,),
        )
        == "existing"
    )
    assert (
        classify(
            source,
            ((source_text, FIRST),),
            candidate,
            (("CAFE STUDIO", FIRST),),
            references=(source_text,),
        )
        == "unavailable"
    )


def test_cross_line_span_preserves_order_and_adjacency() -> None:
    source = canvas(((FIRST, "black"), (SECOND, "black"), (THIRD, "black")))
    candidate = canvas(((FIRST, "black"), (SECOND, "black"), (OUTSIDE, "red")))
    first, second = SPLIT_CAPTION
    read_lines = ((first, FIRST), (second, SECOND))
    # A span across both OCR lines must correspond to a contiguous source span.
    span = len("SharedStudioCaption")
    assert classify(source, read_lines, candidate, read_lines, span=span) == "existing"
    assert (
        classify(
            source,
            ((first, FIRST), ("Intervening", THIRD), (second, SECOND)),
            candidate,
            read_lines,
            span=span,
        )
        == "unavailable"
    )
    assert (
        classify(source, ((second, SECOND), (first, FIRST)), candidate, read_lines, span=span)
        == "unavailable"
    )


def test_proven_new_occurrence_dominates_a_separate_unresolved_occurrence() -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "red"), (SECOND, "black")))
    assert (
        classify(
            source,
            ((CAPTION, FIRST),),
            candidate,
            ((CAPTION, FIRST), (CAPTION, SECOND)),
        )
        == "new"
    )


def test_mapping_failure_cannot_exempt_changed_bytes() -> None:
    source = canvas(((FIRST, "black"), (SECOND, "black")))
    candidate = canvas(((FIRST, "black"), (SECOND, "black"), (OUTSIDE, "red")))
    rows = (("Cafe", FIRST), ("\u0301 Studio Caption", SECOND))
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (proof(source, rows),))
    reading = proof(candidate, rows)
    assert matches(reading, ("Café Studio Caption",)) is None
    assert (
        attribute_reference_matches(
            None, scope=bound, baseline=baseline, candidate=candidate, reader=reading
        )
        == "unavailable"
    )


@pytest.mark.parametrize(
    "field",
    [
        "original_sha256",
        "prepared_sha256",
        "original_prompt_sha256",
        "ledger_sha256",
        "reference_roster_sha256",
        "job_id",
    ],
)
def test_stale_source_scope_is_unavailable(field: str) -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (proof(source, ((CAPTION, FIRST),)),))
    reading = proof(candidate, ((CAPTION, FIRST),))
    stale = replace(bound, **{field: "different-job" if field == "job_id" else "b" * 64})
    assert (
        attribute_reference_matches(
            matches(reading), scope=stale, baseline=baseline, candidate=candidate, reader=reading
        )
        == "unavailable"
    )


@pytest.mark.parametrize(
    "field", ["reader", "model", "service_identity", "frame", "size", "reader_size"]
)
def test_distinct_reader_or_coordinate_proof_is_unavailable(field: str) -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (proof(source, ((CAPTION, FIRST),)),))
    changes: dict[str, object] = {
        "reader": "paddleocr_vl",
        "model": "other-model",
        "service_identity": "b" * 64,
        "frame": "oriented_pixels",
        "size": (65, 32),
        "reader_size": (32, 16),
    }
    reading = proof(candidate, ((CAPTION, FIRST),), **{field: changes[field]})
    assert (
        attribute_reference_matches(
            matches(reading), scope=bound, baseline=baseline, candidate=candidate, reader=reading
        )
        == "unavailable"
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"complete": False},
        {"truncated": True},
        {"malformed_rows": 1},
        {"service_identity": "not-a-sha256"},
    ],
)
def test_incomplete_or_unidentified_reader_cannot_form_source_proof(
    updates: dict[str, Any],
) -> None:
    source = canvas(((FIRST, "black"),))
    reply = response(source, ((CAPTION, FIRST),), **updates)
    assert candidate_reader_proof(source, "surya", reply) is None


def test_observed_reader_binds_source_digest_and_effective_model_identity() -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    rows = ((CAPTION, FIRST),)
    source_read = proof(source, rows, reader="vlm", observed_model="actual-model")
    baseline = source_text_baseline(bound, source, (source_read,))
    same = proof(candidate, rows, reader="vlm", observed_model="actual-model")
    other = proof(candidate, rows, reader="vlm", observed_model="other-model")
    assert (
        attribute_reference_matches(
            matches(same), scope=bound, baseline=baseline, candidate=candidate, reader=same
        )
        == "existing"
    )
    assert (
        attribute_reference_matches(
            matches(other), scope=bound, baseline=baseline, candidate=candidate, reader=other
        )
        == "unavailable"
    )
    reply = response(
        candidate,
        rows,
        reader="vlm",
        observed_model="actual-model",
        observed_sha256=source.descriptor.sha256,
    )
    assert candidate_reader_proof(candidate, "vlm", reply) is None
    assert candidate_reader_proof(candidate, "vlm", response(candidate, rows, reader="vlm")) is None


@pytest.mark.parametrize(
    "problem",
    [
        "missing_boxes",
        "source_transparent",
        "candidate_transparent",
        "orientation",
        "different_size",
        "shifted_box",
    ],
)
def test_unproven_frame_or_region_is_unavailable(problem: str) -> None:
    source = canvas(((FIRST, "black"),), transparent=problem == "source_transparent")
    candidate = canvas(
        ((FIRST, "black"), (OUTSIDE, "red")),
        transparent=problem == "candidate_transparent",
        orientation=2 if problem == "orientation" else 1,
        size=(65, 32) if problem == "different_size" else SIZE,
    )
    shifted: Box = (2.5, 2, 26, 10)
    row = ((CAPTION, shifted if problem == "shifted_box" else FIRST),)
    assert (
        classify(
            source, ((CAPTION, None if problem == "missing_boxes" else FIRST),), candidate, row
        )
        == "unavailable"
    )


def test_missing_or_substituted_baseline_and_candidate_cannot_prove_existing() -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    source_reading = proof(source, ((CAPTION, FIRST),))
    candidate_reading = proof(candidate, ((CAPTION, FIRST),))
    baseline = source_text_baseline(bound, source, (source_reading,))
    assert baseline is not None
    assert source_text_baseline(bound, source, ()) is None
    assert source_text_baseline(bound, source, (source_reading, None)) is None
    assert source_text_baseline(bound, source, (source_reading, source_reading)) is None
    assert source_text_baseline(bound, candidate, (candidate_reading,)) is None
    assert source_text_baseline(bound, source, (candidate_reading,)) is None
    for bad_baseline, bad_reader, bad_candidate in (
        (None, candidate_reading, candidate),
        (baseline, None, candidate),
        (baseline, source_reading, candidate),
        (replace(baseline, image=candidate), candidate_reading, candidate),
        (baseline, candidate_reading, candidate.model_copy(update={"data": source.data})),
    ):
        assert (
            attribute_reference_matches(
                frozenset({(0, 0)}),
                scope=bound,
                baseline=bad_baseline,
                candidate=bad_candidate,
                reader=bad_reader,
            )
            == "unavailable"
        )
    assert (
        candidate_reader_proof(
            source.model_copy(update={"data": candidate.data}),
            "surya",
            response(source, ((CAPTION, FIRST),)),
        )
        is None
    )
    reference = canvas(((FIRST, "black"),), role=ImageRole.REFERENCE)
    assert (
        candidate_reader_proof(reference, "surya", response(reference, ((CAPTION, FIRST),))) is None
    )


def test_inconsistent_ocr_geometry_and_invalid_match_ranges_cannot_prove_existing() -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    source_reading = proof(source, ((CAPTION, FIRST),))
    baseline = source_text_baseline(bound, source, (source_reading,))
    reply = response(candidate, ((CAPTION, FIRST),))
    result = reply.results[0].model_copy(update={"plain_text": "inconsistent"})
    reading = candidate_reader_proof(
        candidate, "surya", reply.model_copy(update={"results": (result,)})
    )
    assert reading is not None and reading.boxes is None
    assert (
        attribute_reference_matches(
            matches(reading), scope=bound, baseline=baseline, candidate=candidate, reader=reading
        )
        == "unavailable"
    )
    for invalid in (frozenset({(-1, 0)}), frozenset({(0, 1)}), frozenset({(0, -1)})):
        assert (
            attribute_reference_matches(
                invalid, scope=bound, baseline=baseline, candidate=source, reader=source_reading
            )
            == "unavailable"
        )
    assert (
        source_text_baseline(bound, source, (replace(source_reading, identity_sha256="invalid"),))
        is None
    )


@pytest.mark.parametrize(
    "box",
    [
        (-1, 2, 26, 10),
        (2, 2, 65, 10),
        (True, 2, 26, 10),
        (float("nan"), 2, 26, 10),
        (2, 2, 26),
        ("2", 2, 26, 10),
    ],
)
def test_invalid_box_cannot_prove_an_existing_occurrence(box: object) -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (OUTSIDE, "red")))
    bound = scope(source)
    baseline = source_text_baseline(bound, source, (proof(source, ((CAPTION, FIRST),)),))
    reply = response(candidate, ((CAPTION, FIRST),))
    original = reply.results[0]
    line = original.lines[0].model_copy(update={"box": box})
    result = original.model_copy(update={"lines": (line,)})
    reading = candidate_reader_proof(
        candidate, "surya", reply.model_copy(update={"results": (result,)})
    )
    assert reading is not None and reading.boxes is None
    assert (
        attribute_reference_matches(
            matches(reading), scope=bound, baseline=baseline, candidate=candidate, reader=reading
        )
        == "unavailable"
    )


@settings(max_examples=30)
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=4, max_size=16))
def test_new_separate_copy_never_inherits_source_occurrence_proof(text: str) -> None:
    source = canvas(((FIRST, "black"),))
    candidate = canvas(((FIRST, "black"), (SECOND, "black")))
    assert (
        classify(
            source,
            ((text, FIRST),),
            candidate,
            ((text, FIRST), (text, SECOND)),
            references=(text,),
            span=len(text),
        )
        == "new"
    )


@settings(max_examples=30)
@given(
    st.sampled_from(["black", "red", "blue", "green"]),
    st.sampled_from(["black", "red", "blue", "green"]),
)
def test_only_exact_local_pixels_can_prove_same_text_and_box(
    source_color: str, candidate_color: str
) -> None:
    source = canvas(((FIRST, source_color),))
    candidate = canvas(((FIRST, candidate_color), (OUTSIDE, "red")))
    assert classify(source, ((CAPTION, FIRST),), candidate, ((CAPTION, FIRST),)) == (
        "existing" if source_color == candidate_color else "unavailable"
    )
