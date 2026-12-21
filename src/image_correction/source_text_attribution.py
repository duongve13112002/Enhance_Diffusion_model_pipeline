"""Private source-occurrence evidence for the existing candidate leak check (R-262).

This module consumes already admitted image bytes and existing OCR responses. It owns no
reader, provider, storage or admission policy.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import unicodedata
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from PIL import Image

from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.image_headers import read_encoded_image_header, read_image_orientation
from image_correction.ocr_contracts import CoordinateFrame, OcrResponse
from image_correction.text_check import ReaderReading, reading_from_response, strict_key

type Box = tuple[float, float, float, float]
type Size = tuple[int, int]
type Occurrences = frozenset[tuple[int, int]] | None
type Attribution = Literal["existing", "new", "unavailable", "no_match"]


def _digest(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True, slots=True)
class SourceTextScope:
    """Bind the caller's validated source selection and leak-check context to one job."""

    job_id: str
    original_sha256: str
    prepared_sha256: str
    original_prompt_sha256: str
    ledger_sha256: str
    reference_roster_sha256: str

    def __post_init__(self) -> None:
        if (
            type(self.job_id) is not str
            or not self.job_id
            or not all(
                _digest(value)
                for value in (
                    self.original_sha256,
                    self.prepared_sha256,
                    self.original_prompt_sha256,
                    self.ledger_sha256,
                    self.reference_roster_sha256,
                )
            )
        ):
            raise ValueError("source text scope invalid")


@dataclass(frozen=True, slots=True)
class CandidateReaderProof:
    """A complete read of the same bytes as the caller's candidate OCR invocation."""

    candidate_sha256: str
    size: Size
    reader_id: str
    identity_sha256: str
    service_identity_sha256: str
    model: str
    frame: CoordinateFrame
    lines: tuple[str, ...] = field(repr=False)
    boxes: tuple[Box, ...] | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class SourceTextBaseline:
    """Job-local evidence from the adopted source's existing candidate OCR read."""

    scope: SourceTextScope
    image: ImagePayload = field(repr=False)
    readers: tuple[CandidateReaderProof, ...] = field(repr=False)


def _bound_candidate(image: ImagePayload) -> bool:
    descriptor = image.descriptor
    if (
        descriptor.role is not ImageRole.CANDIDATE
        or len(image.data) != descriptor.byte_count
        or not _digest(descriptor.sha256)
        or hashlib.sha256(image.data).hexdigest() != descriptor.sha256
    ):
        return False
    try:
        # The descriptor already passed the receiving service's configured pixel bound.
        header = read_encoded_image_header(
            image.data, max_image_pixels=descriptor.size.width * descriptor.size.height
        )
    except ValueError:
        return False
    return (header.width, header.height, header.media_type) == (
        descriptor.size.width,
        descriptor.size.height,
        descriptor.media_type,
    )


def _valid_box(box: Sequence[float], size: Size) -> bool:
    if (
        not isinstance(box, tuple)
        or len(box) != 4
        or any(type(value) not in {float, int} for value in box)
    ):
        return False
    x1, y1, x2, y2 = box
    return 0 <= x1 < x2 <= size[0] and 0 <= y1 < y2 <= size[1]


def _boxes(response: OcrResponse, lines: tuple[str, ...], size: Size) -> tuple[Box, ...] | None:
    item = response.results[0]
    if (
        item.coordinate_frame not in {"stored_pixels", "oriented_pixels"}
        or (item.image_size.width, item.image_size.height) != size
        or (item.reader_input_size.width, item.reader_input_size.height) != size
        or tuple(line.plain_text for line in item.lines) != lines
        or item.plain_text != "\n".join(lines)
    ):
        return None
    boxes: list[Box] = []
    for line in item.lines:
        if (
            line.box is None
            or not _valid_box(line.box, size)
            or not line.plain_text.strip()
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in line.plain_text)
        ):
            return None
        x1, y1, x2, y2 = line.box
        boxes.append((float(x1), float(y1), float(x2), float(y2)))
    return tuple(boxes)


def candidate_reader_proof(
    image: ImagePayload, reader_id: str, response: OcrResponse
) -> CandidateReaderProof | None:
    """Retain the original complete read, with boxes only when their frame is proved."""
    if (
        not _bound_candidate(image)
        or not reader_id
        or response.reader != reader_id
        or not response.model
        or not _digest(response.identity_sha256)
    ):
        return None
    descriptor = image.descriptor
    reading = reading_from_response(reader_id, response, source_sha256=descriptor.sha256)
    if (
        not isinstance(reading, ReaderReading)
        or not reading.is_complete
        or not _digest(reading.identity_sha256)
    ):
        return None
    size = (descriptor.size.width, descriptor.size.height)
    return CandidateReaderProof(
        candidate_sha256=descriptor.sha256,
        size=size,
        reader_id=reader_id,
        identity_sha256=reading.identity_sha256,
        service_identity_sha256=response.identity_sha256,
        model=response.model,
        frame=response.results[0].coordinate_frame,
        lines=reading.lines,
        boxes=_boxes(response, reading.lines, size),
    )


def _proof_binds(proof: CandidateReaderProof, image: ImagePayload) -> bool:
    return (
        proof.candidate_sha256 == image.descriptor.sha256
        and proof.size == (image.descriptor.size.width, image.descriptor.size.height)
        and bool(proof.reader_id)
        and bool(proof.model)
        and _digest(proof.identity_sha256)
        and _digest(proof.service_identity_sha256)
        and proof.frame in {"stored_pixels", "oriented_pixels"}
    )


def source_text_baseline(
    scope: SourceTextScope, image: ImagePayload, readers: Sequence[CandidateReaderProof | None]
) -> SourceTextBaseline | None:
    """Capture only the current job's adopted source and complete existing reader roster."""
    if (
        not readers
        or not _bound_candidate(image)
        or image.descriptor.sha256 != scope.prepared_sha256
    ):
        return None
    proofs = tuple(proof for proof in readers if proof is not None)
    if (
        len(proofs) != len(readers)
        or len({proof.reader_id for proof in proofs}) != len(proofs)
        or any(not _proof_binds(proof, image) for proof in proofs)
    ):
        return None
    return SourceTextBaseline(scope, image, proofs)


def _overlap(first: Box, second: Box) -> bool:
    return (
        first[0] < second[2]
        and second[0] < first[2]
        and first[1] < second[3]
        and second[1] < first[3]
    )


def _unique_box(boxes: tuple[Box, ...], index: int) -> bool:
    return not any(
        index != other and _overlap(boxes[index], box) for other, box in enumerate(boxes)
    )


def _same_reader(source: CandidateReaderProof, candidate: CandidateReaderProof) -> bool:
    return (
        source.reader_id == candidate.reader_id
        and source.identity_sha256 == candidate.identity_sha256
        and source.service_identity_sha256 == candidate.service_identity_sha256
        and source.model == candidate.model
    )


def _verified_layout(proof: CandidateReaderProof) -> bool:
    boxes = proof.boxes
    return (
        proof.frame in {"stored_pixels", "oriented_pixels"}
        and boxes is not None
        and len(boxes) == len(proof.lines)
        and all(_valid_box(box, proof.size) for box in boxes)
    )


def _pixel_frame(image: ImagePayload, opened: Image.Image) -> bool:
    return (
        opened.size == (image.descriptor.size.width, image.descriptor.size.height)
        and read_image_orientation(image.data, opened) == 1
        and not opened.has_transparency_data
    )


def _same_region(source: Image.Image, candidate: Image.Image, box: Box) -> bool:
    # Cover every pixel touched by the same exact OCR coordinates in the original frame.
    region = (math.floor(box[0]), math.floor(box[1]), math.ceil(box[2]), math.ceil(box[3]))
    with (
        source.crop(region) as source_crop,
        candidate.crop(region) as candidate_crop,
        source_crop.convert("RGB") as source_rgb,
        candidate_crop.convert("RGB") as candidate_rgb,
    ):
        return source_rgb.tobytes() == candidate_rgb.tobytes()


def _line_attribution(
    source: CandidateReaderProof,
    candidate: CandidateReaderProof,
    index: int,
    source_pixels: Image.Image,
    candidate_pixels: Image.Image,
) -> tuple[Attribution, int | None]:
    source_boxes = source.boxes
    candidate_boxes = candidate.boxes
    assert source_boxes is not None and candidate_boxes is not None
    if not _unique_box(candidate_boxes, index):
        return "unavailable", None
    box = candidate_boxes[index]
    key = strict_key(candidate.lines[index])
    overlapping = tuple(i for i, source_box in enumerate(source_boxes) if _overlap(box, source_box))
    if len(overlapping) > 1:
        return "unavailable", None
    same_region = _same_region(source_pixels, candidate_pixels, box)
    if overlapping:
        i = overlapping[0]
        if not _unique_box(source_boxes, i):
            return "unavailable", None
        if strict_key(source.lines[i]) == key:
            if source_boxes[i] == box and same_region:
                return "existing", i
            # A changed crop or a different box with the same overlapping text is unresolved.
            return "unavailable", None
    # Changed text in a distinct region is newly present. An identical local region whose
    # reader text differs is contradictory source evidence, not proof of an added occurrence.
    return ("unavailable" if same_region else "new"), None


def _attribute_changed_image(
    occurrences: frozenset[tuple[int, int]],
    source: CandidateReaderProof,
    candidate: CandidateReaderProof,
    source_image: ImagePayload,
    candidate_image: ImagePayload,
) -> Attribution:
    if (
        source.frame != candidate.frame
        or source.size != candidate.size
        or not _verified_layout(source)
        or not _verified_layout(candidate)
    ):
        return "unavailable"
    indices = {index for first, last in occurrences for index in range(first, last + 1)}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with (
                Image.open(io.BytesIO(source_image.data)) as source_pixels,
                Image.open(io.BytesIO(candidate_image.data)) as candidate_pixels,
            ):
                if not (
                    _pixel_frame(source_image, source_pixels)
                    and _pixel_frame(candidate_image, candidate_pixels)
                ):
                    return "unavailable"
                attributed = {
                    index: _line_attribution(
                        source, candidate, index, source_pixels, candidate_pixels
                    )
                    for index in indices
                }
    except (
        ValueError,
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        return "unavailable"
    if any(status == "new" for status, _ in attributed.values()):
        return "new"
    if any(status != "existing" for status, _ in attributed.values()):
        return "unavailable"
    for first, last in occurrences:
        start = attributed[first][1]
        assert start is not None
        if any(attributed[i][1] != start + i - first for i in range(first, last + 1)):
            return "unavailable"
    return "existing"


def attribute_reference_matches(
    occurrences: Occurrences,
    *,
    scope: SourceTextScope,
    baseline: SourceTextBaseline | None,
    candidate: ImagePayload,
    reader: CandidateReaderProof | None,
) -> Attribution:
    """Classify every matched occurrence of one already-admitted candidate reader.

    A result of existing requires either the exact adopted-source bytes or unique, corresponding
    source line geometry and identical local decoded pixels for every matched span. No source
    proof is needed when the unchanged matcher found no relevant reference text.
    """
    if occurrences == frozenset():
        return "no_match"
    if (
        baseline is None
        or reader is None
        or baseline.scope != scope
        or baseline.image.descriptor.sha256 != scope.prepared_sha256
        or not _bound_candidate(baseline.image)
        or not _bound_candidate(candidate)
        or not _proof_binds(reader, candidate)
    ):
        return "unavailable"
    matching = tuple(proof for proof in baseline.readers if proof.reader_id == reader.reader_id)
    if (
        len(matching) != 1
        or not _proof_binds(matching[0], baseline.image)
        or not _same_reader(matching[0], reader)
    ):
        return "unavailable"
    if occurrences is not None and any(
        not 0 <= first <= last < len(reader.lines) for first, last in occurrences
    ):
        return "unavailable"
    if candidate.descriptor.sha256 == scope.prepared_sha256:
        return "existing"
    if occurrences is None:
        return "unavailable"
    return _attribute_changed_image(occurrences, matching[0], reader, baseline.image, candidate)
