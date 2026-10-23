"""Records and reader of the SAM 3 count dump (R3-SAM-COUNT-SWEEP, decision 330).

The dump is a JSONL file: one ``header`` line (identity and bindings), one ``image`` line per
counted image (every candidate above the floor threshold of every asked phrase), one
``image_error`` line per image that failed, and a closing ``footer`` line. Lines are written
and flushed one at a time, so a crash keeps what was written; ``read_dump`` drops a torn last
line and reports the dump as incomplete instead of guessing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

from image_correction.contracts import Sha256Digest
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.safe_artifact_io import read_at_most
from image_correction.sam_mask_rle import RunLengthMask

DUMP_SCHEMA: Final = "sam-count-dump/1"

VariantKind = Literal["route", "singular", "plural", "oracle"]
VARIANT_KINDS: Final[tuple[VariantKind, ...]] = ("route", "singular", "plural", "oracle")
FooterStatus = Literal["complete", "incomplete", "cancelled", "failed"]

UnitScore = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class DumpError(Exception):
    """The dump file is unreadable, altered or not the expected one."""


class _Rec(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class DumpModel(_Rec):
    """The SAM 3 identity and postprocessing the dump was produced with."""

    repository: StrictStr
    revision: StrictStr
    transformers_version: StrictStr
    dtype: Literal["bfloat16", "float16", "float32"]
    attention_backend: StrictStr
    allow_tf32: StrictBool
    mask_threshold: UnitScore
    floor_threshold: UnitScore
    devices: tuple[StrictStr, ...] = Field(min_length=1)


class TrialPhrases(_Rec):
    """The phrase of each variant kind asked for one trial (``None``: not available)."""

    case_id: StrictStr
    index: StrictInt = Field(ge=0)
    concept_refusal: StrictStr | None
    phrases: dict[VariantKind, StrictStr | None]

    @model_validator(mode="after")
    def validate_kinds(self) -> Self:
        if set(self.phrases) != set(VARIANT_KINDS):
            raise ValueError("a trial records every variant kind")
        return self


class VariantNotRun(_Rec):
    variant: StrictStr
    reason: StrictStr


class SourceReport(_Rec):
    path: StrictStr
    sha256: Sha256Digest


class RleRecord(_Rec):
    size: tuple[StrictInt, StrictInt]
    counts: tuple[StrictInt, ...]

    def mask(self) -> RunLengthMask:
        return RunLengthMask(height=self.size[0], width=self.size[1], counts=self.counts)

    @model_validator(mode="after")
    def validate_runs(self) -> Self:
        self.mask()
        return self


class CandidateRecord(_Rec):
    """One candidate: ``score`` is ``sigmoid(logit) * sigmoid(presence)``, the production score."""

    score: UnitScore
    object_score: UnitScore
    box: tuple[StrictFloat, StrictFloat, StrictFloat, StrictFloat]
    area: StrictInt = Field(ge=0)
    rle: RleRecord

    @model_validator(mode="after")
    def validate_area(self) -> Self:
        if self.rle.mask().area != self.area:
            raise ValueError("a candidate's area equals its mask area")
        return self


class QueryRecord(_Rec):
    """One phrase on one image. ``candidates`` are the highest scoring, descending."""

    phrase: StrictStr
    presence: UnitScore
    # Candidates above the floor before the ``max_candidates`` cut.
    raw_count: StrictInt = Field(ge=0)
    truncated: StrictBool
    candidates: tuple[CandidateRecord, ...]

    @model_validator(mode="after")
    def validate_query(self) -> Self:
        scores = [item.score for item in self.candidates]
        if scores != sorted(scores, reverse=True):
            raise ValueError("candidates are in descending score order")
        if self.raw_count < len(self.candidates) or self.truncated != (
            self.raw_count > len(self.candidates)
        ):
            raise ValueError("raw_count and truncated must match the stored candidates")
        return self


class DumpHeader(_Rec):
    type: Literal["header"]
    schema_id: Literal["sam-count-dump/1"] = Field(alias="schema")
    set_id: StrictStr
    set_sha256: Sha256Digest
    source_report: SourceReport
    profile_sha256: Sha256Digest
    model: DumpModel
    # The route's ``count_verification.sam.max_count`` the counts are held to.
    max_count: StrictInt = Field(ge=1)
    max_candidates: StrictInt = Field(ge=1)
    trials: tuple[TrialPhrases, ...]
    variants_not_run: tuple[VariantNotRun, ...]
    images_planned: StrictInt = Field(ge=0)


class ImageRecord(_Rec):
    type: Literal["image"]
    image_sha256: Sha256Digest
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    queries: tuple[QueryRecord, ...]

    @model_validator(mode="after")
    def validate_image(self) -> Self:
        phrases = [item.phrase for item in self.queries]
        if len(phrases) != len(set(phrases)):
            raise ValueError("an image records each phrase once")
        for query in self.queries:
            for candidate in query.candidates:
                if candidate.rle.size != (self.height, self.width):
                    raise ValueError("a candidate mask has the image size")
        return self


MAX_ERROR_DETAIL: Final = 1000  # protocol-bound: a record line stays small


class ImageErrorRecord(_Rec):
    type: Literal["image_error"]
    image_sha256: Sha256Digest
    code: StrictStr
    attempts: StrictInt = Field(ge=1)
    # "ExceptionClass: message" of the last attempt; absent in dumps written before the field.
    detail: StrictStr | None = Field(default=None, max_length=MAX_ERROR_DETAIL)


class FooterRecord(_Rec):
    type: Literal["footer"]
    status: FooterStatus
    images_written: StrictInt = Field(ge=0)
    images_failed: StrictInt = Field(ge=0)
    reason: StrictStr | None


def encode_line(record: BaseModel) -> bytes:
    """One JSONL line (compact, UTF-8, ``\\n`` terminated, no NaN)."""

    text = json.dumps(
        record.model_dump(mode="json", by_alias=True),
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return text.encode("utf-8") + b"\n"


@dataclass(frozen=True, slots=True)
class DumpData:
    header: DumpHeader
    images: dict[str, ImageRecord]
    errors: dict[str, ImageErrorRecord]
    footer: FooterRecord | None
    torn_tail: bool
    sha256: str

    @property
    def complete(self) -> bool:
        """A closed dump whose every planned image was written and none failed."""

        return (
            self.footer is not None
            and self.footer.status == "complete"
            and not self.torn_tail
            and not self.errors
            and len(self.images) == self.header.images_planned
        )


def _no_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


def _parse_line(line: bytes) -> BaseModel:
    document = loads_bounded(
        line.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH, parse_constant=_no_constant
    )
    if not isinstance(document, dict):
        raise ValueError("a dump line is a JSON object")
    kind = document.get("type")
    models: dict[str, type[BaseModel]] = {
        "header": DumpHeader,
        "image": ImageRecord,
        "image_error": ImageErrorRecord,
        "footer": FooterRecord,
    }
    model = models.get(kind) if isinstance(kind, str) else None
    if model is None:
        raise ValueError("a dump line has an unknown type")
    return model.model_validate(document)


def read_dump(path: Path, *, max_bytes: int) -> DumpData:
    """Read a dump; a torn last line is dropped (``torn_tail``), any other defect refuses."""

    try:
        with path.open("rb") as handle:
            data = read_at_most(handle, max_bytes + 1)
    except OSError as error:
        raise DumpError("the dump could not be read") from error
    if len(data) > max_bytes:
        raise DumpError("the dump exceeds its size bound")
    lines = data.split(b"\n")
    # A written line ends with a newline, so the part after the last newline is a torn tail
    # (empty when the file ends cleanly).
    torn = lines.pop() != b""
    parsed: list[BaseModel] = []
    for number, line in enumerate(lines, start=1):
        try:
            parsed.append(_parse_line(line))
        except (ValueError, ValidationError, UnicodeDecodeError) as error:
            if number == len(lines) and number > 1:
                torn = True  # a damaged final line is a torn write, not a data defect
                break
            raise DumpError(f"dump line {number} is invalid") from error
    if not parsed or not isinstance(parsed[0], DumpHeader):
        raise DumpError("the dump does not start with a header")
    header = parsed[0]
    images: dict[str, ImageRecord] = {}
    errors: dict[str, ImageErrorRecord] = {}
    footer: FooterRecord | None = None
    for record in parsed[1:]:
        if footer is not None:
            raise DumpError("the dump has records after its footer")
        if isinstance(record, ImageRecord):
            if record.image_sha256 in images or record.image_sha256 in errors:
                raise DumpError("an image appears twice in the dump")
            images[record.image_sha256] = record
        elif isinstance(record, ImageErrorRecord):
            if record.image_sha256 in images or record.image_sha256 in errors:
                raise DumpError("an image appears twice in the dump")
            errors[record.image_sha256] = record
        elif isinstance(record, FooterRecord):
            footer = record
        else:
            raise DumpError("the dump has a second header")
    return DumpData(
        header=header,
        images=images,
        errors=errors,
        footer=footer,
        torn_tail=torn,
        sha256=hashlib.sha256(data).hexdigest(),
    )
