"""Application-owned, byte-bound OCR decisions. OCR replies never define obligations."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import math
import re
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator, Mapping, Sequence
from concurrent.futures import CancelledError, Future
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Protocol

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, StrictInt

from image_correction.change_kinds import ChangeScope
from image_correction.config import ResolvedRuntimeSettings, TextVerificationSettings
from image_correction.contracts import ImageSize, RegistryId, Sha256Digest
from image_correction.editor_contracts import ImagePayload
from image_correction.masking import validate_mask_png
from image_correction.ocr_contracts import (
    CLOUD_OCR_READERS,
    OBSERVED_READERS,
    READER_BUDGET_EXHAUSTED,
    OcrResponse,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.resources import wait_non_abandonable_task
from image_correction.source_mark_evidence import (
    SourceMarkOutcome,
    SourceMarkRecord,
    combine_outcomes,
)
from image_correction.text_check import (
    TEXT_READERS_DISAGREE,
    ReaderReading,
    TextExpectation,
    lenient_key,
    reading_from_response,
    strict_key,
)
from image_correction.text_expectations import plan_text_expectations
from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING:
    # ``mark_inventory`` imports this module (``box_scopes``); its names load lazily here.
    from image_correction.cloud_mark_judge import MarkJobScope
    from image_correction.mark_inventory import (
        MarkInventoryCapability,
        MarkJudge,
        MarkSourceReading,
        NonTextVerdict,
    )

type Box = tuple[int, int, int, int]
type Size = tuple[int, int]
_LOGGER = logging.getLogger(__name__)
TEXT_SCOPE_PLAN_SHA256 = "candidate_text_plan_sha256"


def text_scope_plan_digest(metadata: Mapping[str, object]) -> str | None:
    raw = metadata.get(TEXT_SCOPE_PLAN_SHA256)
    return raw if isinstance(raw, str) and re.fullmatch(r"[0-9a-f]{64}", raw) else None


class TextOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNVERIFIED = "unverified"


class MarkScope(StrEnum):
    OUTSIDE = "outside"
    OVERLAP = "overlap"
    INSIDE = "inside"


class BoundOcrReader(Protocol):
    @property
    def reader_id(self) -> str: ...

    async def read_bound(self, data: bytes, *, deadline_monotonic: float) -> OcrResponse: ...


@dataclass(frozen=True, slots=True)
class ScopedText:
    expectation: TextExpectation
    requirement_ids: tuple[str, ...]
    region: Box | None
    global_scope: bool
    # Explicit text and replacement text use strict NFC regardless of the profile's default.
    strict: bool
    target_scope: bool = True

    @property
    def has_scope(self) -> bool:
        if self.region is None:
            return self.global_scope and not self.requirement_ids
        return bool(self.requirement_ids) and not self.global_scope


@dataclass(frozen=True, slots=True)
class FrozenTextPlan:
    obligations: tuple[ScopedText, ...]
    sha256: str
    problem: str | None


def freeze_text_plan(
    ledger: RequirementLedger,
    prompt: str,
    requested: Sequence[str],
    settings: TextVerificationSettings,
    *,
    mode: str,
    global_request_scope: bool,
    regions: Mapping[str, Box],
    explicit_check: bool = False,
) -> FrozenTextPlan | None:
    plan = plan_text_expectations(
        ledger=ledger,
        prompt=prompt,
        request_texts=requested,
        max_expected_texts=settings.max_expected_texts,
        max_expected_text_characters=settings.max_expected_text_characters,
    )
    no_plan = plan.status in {"none", "planner_unavailable"}
    if not requested and no_plan and not explicit_check:
        return None
    obligations: list[ScopedText] = []
    problem = "text_not_checked" if no_plan else plan.problems[0] if plan.problems else None
    if mode not in {"strict", "lenient"}:
        problem = "text_check_mode_unavailable"
    if plan.planner == "untrusted" and requested:
        problem = problem or "text_planner_unverified"
    for row in plan.expectations:
        ids = row.requirement_ids
        boxes = {regions.get(item_id) for item_id in ids}
        region = next(iter(boxes)) if len(boxes) == 1 and row.scope is ChangeScope.TARGET else None
        item = ScopedText(
            row.expectation,
            ids,
            region,
            not ids and row.scope is None and global_request_scope,
            mode == "strict" or row.provenance != "planner" or bool(ids),
            row.scope is ChangeScope.TARGET,
        )
        obligations.append(item)
        if not item.has_scope:
            problem = problem or "text_scope_unverified"
    frozen = tuple(obligations)
    digest = _digest_document(
        [
            ledger.sha256,
            mode,
            [
                [
                    x.expectation.kind,
                    x.expectation.text,
                    x.requirement_ids,
                    x.region,
                    x.global_scope,
                    x.strict,
                ]
                for x in frozen
            ],
            problem,
        ]
    )
    return FrozenTextPlan(frozen, digest, problem or (None if frozen else "text_plan_unverified"))


def bind_reviewed_text_scope(plan: FrozenTextPlan, regions: Mapping[str, Box]) -> FrozenTextPlan:
    if plan.problem != "text_scope_unverified":
        return plan
    obligations = []
    for item in plan.obligations:
        if not item.has_scope and item.target_scope and item.requirement_ids:
            boxes = {regions.get(requirement_id) for requirement_id in item.requirement_ids}
            if len(boxes) == 1 and None not in boxes:
                item = replace(item, region=boxes.pop())
        obligations.append(item)
    frozen = tuple(obligations)
    if not frozen or not all(item.has_scope for item in frozen):
        return plan
    digest = _digest_document([plan.sha256, [item.region for item in frozen]])
    return FrozenTextPlan(frozen, digest, None)


class ReviewedTextScope(BaseModel):
    """Rendered support in one stored-pixel frame, bound to the exact candidate."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    schema_version: Literal["text-scope/1"] = "text-scope/1"
    plan_sha256: Sha256Digest
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    size: ImageSize
    regions: dict[RegistryId, tuple[StrictInt, StrictInt, StrictInt, StrictInt]]

    def bind(
        self, plan: FrozenTextPlan, *, source_sha256: str, candidate: bytes, candidate_sha256: str
    ) -> FrozenTextPlan:
        if (
            self.plan_sha256 != plan.sha256
            or self.source_sha256 != source_sha256
            or self.candidate_sha256 != candidate_sha256
            or hashlib.sha256(candidate).hexdigest() != candidate_sha256
            or _frame(candidate) != (self.size.width, self.size.height)
        ):
            return plan
        bounds: Box = (0, 0, self.size.width, self.size.height)
        return bind_reviewed_text_scope(
            plan,
            {
                key: box
                for key, box in self.regions.items()
                if _inside(box, bounds) and box[0] < box[2] and box[1] < box[3]
            },
        )


@dataclass(frozen=True, slots=True, order=True)
class TextMark:
    text: str
    box: Box


@dataclass(frozen=True, slots=True)
class TextRead:
    identity: str
    marks: tuple[TextMark, ...]


@dataclass(frozen=True, slots=True)
class TextReads:
    sha256: str
    size: Size | None
    rows: tuple[TextRead, ...]
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TextEvidence:
    candidate_sha256: str
    obligations_sha256: str
    outcome: TextOutcome
    reason: str
    reader_identities: tuple[str, ...] = ()

    def document(self) -> dict[str, str | list[str]]:
        return {
            "schema": "candidate-text/1",
            "candidate_sha256": self.candidate_sha256,
            "obligations_sha256": self.obligations_sha256,
            "outcome": self.outcome.value,
            "reason": self.reason,
            "reader_identities": list(self.reader_identities),
        }


def _digest_document(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _frame(data: bytes) -> Size | None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            if (
                image.getexif().get(274, 1) != 1  # EXIF orientation tag, normal storage order.
                or getattr(image, "n_frames", 1) != 1
                or "A" in image.getbands()
                or "transparency" in image.info
            ):
                return None
            return image.size
    except (ValueError, OSError, Image.DecompressionBombError, UnidentifiedImageError):
        return None


def _boxed_response(
    reader_id: str, response: OcrResponse, digest: str, size: Size
) -> tuple[TextRead | None, str | None]:
    if response.reader != reader_id or response.reader not in OBSERVED_READERS:
        return None, "text_source_receipt_unverified"
    reading = reading_from_response(reader_id, response, source_sha256=digest)
    if not isinstance(reading, ReaderReading):
        return None, reading.reason_code
    result = response.results[0]
    if result.truncated:
        return None, "text_reader_truncated"
    if result.malformed_rows:
        return None, "text_reader_malformed"
    if not reading.is_complete:
        return None, "text_reader_incomplete"
    if (
        result.coordinate_frame not in {"stored_pixels", "oriented_pixels"}
        or (result.image_size.width, result.image_size.height) != size
        or (result.reader_input_size.width, result.reader_input_size.height) != size
    ):
        return None, "text_frame_unverified"
    marks: list[TextMark] = []
    for line in result.lines:
        if line.box is None:
            return None, "text_geometry_unverified"
        if any(
            unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in line.text + line.plain_text
        ):
            return None, "text_output_controls"
        if not line.plain_text.strip():
            return None, "text_reader_incomplete"
        x1, y1, x2, y2 = line.box
        marks.append(
            TextMark(
                strict_key(line.plain_text),
                (math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2)),
            )
        )
    if not marks and result.plain_text.strip():
        return None, "text_geometry_unverified"
    if len(set(marks)) != len(marks):
        return None, "text_geometry_unverified"
    return TextRead(reading.identity_sha256, tuple(marks)), None


class CandidateTextChecker:
    def __init__(
        self,
        settings: TextVerificationSettings,
        readers: Callable[[], Sequence[BoundOcrReader]],
        *,
        cloud_authorized: bool = False,
    ) -> None:
        self.settings = settings
        self._readers = readers
        self._cloud_authorized = cloud_authorized

    @property
    def can_attest(self) -> bool:
        quorum = self.settings.min_agreeing_readers
        return (
            quorum is not None
            and sum(item.reader_id in OBSERVED_READERS for item in self.settings.readers) >= quorum
        )

    def freeze(
        self,
        ledger: RequirementLedger,
        prompt: str,
        requested: Sequence[str],
        *,
        mode: str,
        global_request_scope: bool,
        explicit_check: bool = False,
    ) -> FrozenTextPlan | None:
        return freeze_text_plan(
            ledger,
            prompt,
            requested,
            self.settings,
            mode=mode,
            global_request_scope=global_request_scope,
            regions={},
            explicit_check=explicit_check,
        )

    async def read(self, data: bytes, *, deadline_monotonic: float, allow_cloud: bool) -> TextReads:
        digest = hashlib.sha256(data).hexdigest()
        size = _frame(data)
        if size is None:
            return TextReads(digest, None, (), ("text_frame_unverified",))
        try:
            readers = tuple(self._readers())
        except Exception:
            return TextReads(digest, size, (), ("text_reader_unavailable",))

        async def ask(reader: BoundOcrReader) -> tuple[TextRead | None, str | None]:
            if reader.reader_id not in OBSERVED_READERS:
                return None, "text_source_receipt_unverified"
            if reader.reader_id in CLOUD_OCR_READERS and not (
                allow_cloud and self._cloud_authorized
            ):
                return None, "text_reader_cloud_not_authorized"
            try:
                response = await reader.read_bound(data, deadline_monotonic=deadline_monotonic)
            except Exception as error:
                if getattr(error, "code", None) == READER_BUDGET_EXHAUSTED:
                    return None, READER_BUDGET_EXHAUSTED
                return None, "text_reader_unavailable"
            return _boxed_response(reader.reader_id, response, digest, size)

        replies = await asyncio.gather(*(ask(reader) for reader in readers))
        eligible = tuple(row for row, _ in replies if row is not None)
        identities = Counter(row.identity for row in eligible)
        problems = {reason for _, reason in replies if reason is not None}
        if len(identities) != len(eligible):
            problems.add("text_duplicate_reader")
        return TextReads(
            digest,
            size,
            tuple(row for row in eligible if identities[row.identity] == 1),
            tuple(sorted(problems)),
        )


def candidate_text_from_settings(resolved: ResolvedRuntimeSettings) -> CandidateTextChecker | None:
    from image_correction.ocr_client import text_readers_from_settings

    settings = resolved.settings.text_verification
    if settings is None or not settings.readers:
        return None
    return CandidateTextChecker(
        settings,
        lambda: text_readers_from_settings(resolved),
        cloud_authorized=resolved.settings.policy.allow_cloud,
    )


def _inside(mark: Box, region: Box) -> bool:
    return (
        region[0] <= mark[0] < mark[2] <= region[2] and region[1] <= mark[1] < mark[3] <= region[3]
    )


def _intersects(mark: Box, region: Box) -> bool:
    return max(mark[0], region[0]) < min(mark[2], region[2]) and max(mark[1], region[1]) < min(
        mark[3], region[3]
    )


def _vote_outcome(votes: Sequence[TextOutcome], quorum: int) -> tuple[TextOutcome, str]:
    good = votes.count(TextOutcome.PASSED)
    bad = votes.count(TextOutcome.FAILED)
    if good and bad:
        return TextOutcome.UNVERIFIED, TEXT_READERS_DISAGREE
    if good >= quorum:
        return TextOutcome.PASSED, "text_matched"
    if bad >= quorum:
        return TextOutcome.FAILED, "text_mismatch"
    return TextOutcome.UNVERIFIED, "text_quorum_not_met"


def _next_marks(
    runs: Sequence[tuple[Box, str]], order: Sequence[int], position: int, axis: int, direction: int
) -> Iterator[int]:
    cross = 1 - axis
    front, back = (axis, axis + 2) if direction == 1 else (axis + 2, axis)
    box = runs[order[position]][0]
    nearest: int | None = None
    for other_index in order[position + 1 :]:
        other = runs[other_index][0]
        if direction * (other[front] - box[front]) <= 0:
            continue
        gap = max(0, direction * (other[front] - box[back]))
        if nearest is not None and gap > nearest:
            break
        if max(box[cross], other[cross]) <= min(box[cross + 2], other[cross + 2]):
            nearest = gap
            yield other_index


def _next_reading_marks(
    runs: Sequence[tuple[Box, str]], order: Sequence[int], position: int, axis: int, direction: int
) -> Iterator[int]:
    index = order[position]
    for other in _next_marks(runs, order, position, axis, direction):
        # Horizontal direction comes from the OCR line sequence, without inferring a script.
        if (axis == 1 or index < other) and not _intersects(runs[index][0], runs[other][0]):
            yield other


_READING_DIRECTIONS = ((1, 1), (0, 1), (0, -1))


def _split_occurrence(
    needle: str, runs: Sequence[tuple[Box, str]], *, ordered: bool = False, strict: bool = False
) -> bool:
    # Each direction is acyclic. A state is only a box and a consumed needle prefix,
    # so ties and ambiguous whitespace cannot create a search over permutations.
    prefixes = [
        {
            width
            for width in range(1, min(len(text), len(needle) - 1) + 1)
            if needle.startswith(text[-width:])
        }
        for _, text in runs
    ]
    if not any(prefixes):
        return False
    separators = (" ",) if strict else ("",) if ordered else ("", " ")
    directions = _READING_DIRECTIONS if ordered else (*_READING_DIRECTIONS, (1, -1))
    next_marks = _next_reading_marks if ordered else _next_marks
    for axis, direction in directions:
        front = axis if direction == 1 else axis + 2
        order = sorted(range(len(runs)), key=lambda index: direction * runs[index][0][front])
        incoming: list[set[int]] = [set() for _ in runs]
        for position, index in enumerate(order):
            text = runs[index][1]
            if not text:
                continue
            offsets = prefixes[index].copy()
            for offset in incoming[index]:
                remaining = needle[offset:]
                for separator in separators:
                    part = separator + text
                    if part.startswith(remaining):
                        return True
                    if remaining.startswith(part):
                        offsets.add(offset + len(part))
            if offsets:
                for other_index in next_marks(runs, order, position, axis, direction):
                    incoming[other_index].update(offsets)
    return False


def _present_run(needle: str, runs: Sequence[tuple[Box, str]], *, strict: bool) -> tuple[int, ...]:
    # Keep one path per consumed prefix and box. Extra marks remain visible to the caller.
    for axis, direction in _READING_DIRECTIONS:
        front = axis if direction == 1 else axis + 2
        order = sorted(range(len(runs)), key=lambda index: direction * runs[index][0][front])
        incoming: list[dict[int, tuple[int, ...]]] = [{} for _ in runs]
        for position, index in enumerate(order):
            text = runs[index][1]
            if not text:
                continue
            prefixes: dict[int, tuple[int, ...]] = {}
            for start, preceding in ((0, ()), *incoming[index].items()):
                if preceding and strict:
                    after_break = len(needle) - len(needle[start:].lstrip())
                    if after_break == start:
                        continue
                    start = after_break
                if needle.startswith(text, start):
                    path = (*preceding, index)
                    end = start + len(text)
                    if end == len(needle):
                        return path
                    prefixes[end] = path
            if prefixes:
                for other in _next_reading_marks(runs, order, position, axis, direction):
                    incoming[other].update(prefixes)
    return ()


def _absence_conflicted(needle: str, marks: Sequence[TextMark], exempt: set[str]) -> bool:
    needle = " ".join(needle.split())
    if not needle:
        return True
    # Keep exempt boxes in the geometry so they cannot join runs on either side.
    runs = [
        (mark.box, "" if mark.text in exempt else " ".join(strict_key(mark.text).split()))
        for mark in marks
    ]
    return any(needle in text for _, text in runs) or _split_occurrence(needle, runs)


def _judge_row(row: TextRead, plan: FrozenTextPlan) -> tuple[TextOutcome, bool]:
    uncertain = False
    extra = False
    checked: set[TextMark] = set()
    matched: set[TextMark] = set()
    for item in plan.obligations:
        region = item.region
        if region is not None and any(
            _intersects(mark.box, region) and not _inside(mark.box, region) for mark in row.marks
        ):
            uncertain = True
            continue
        scoped = tuple(mark for mark in row.marks if region is None or _inside(mark.box, region))
        if not scoped:
            uncertain = True
            continue
        expect = item.expectation
        if expect.kind == "none":
            return TextOutcome.FAILED, False
        if expect.text is None:
            uncertain = True
            continue
        key = strict_key if item.strict or expect.kind == "absent" else lenient_key
        needle = key(expect.text)
        if not needle.strip():
            uncertain = True
            continue
        if expect.kind == "present":
            runs = [(mark.box, key(mark.text)) for mark in scoped]
            checked.update(mark for mark, (_, text) in zip(scoped, runs, strict=True) if text)
            exact = _present_run(needle, runs, strict=item.strict)
            if exact:
                matched.update(scoped[index] for index in exact)
            else:
                content = [(box, " ".join(text.split())) for box, text in runs]
                expected = " ".join(needle.split())
                if not expected:
                    uncertain = True
                elif any(expected in text for _, text in content) or _split_occurrence(
                    expected, content, ordered=True, strict=item.strict
                ):
                    extra = True
                else:
                    return TextOutcome.FAILED, False
        elif expect.kind == "absent":
            exact_replacements = {
                strict_key(other.expectation.text)
                for other in plan.obligations
                if region is not None
                and other.requirement_ids
                and other.region == region
                and other.expectation.kind == "present"
                and other.expectation.text is not None
                and strict_key(other.expectation.text) != needle
            }
            if len(exact_replacements) != 1:
                exact_replacements.clear()
            if _absence_conflicted(needle, scoped, exact_replacements):
                uncertain = True
        else:
            uncertain = True
    extra = extra or bool(checked - matched)
    return (TextOutcome.UNVERIFIED if uncertain or extra else TextOutcome.PASSED), extra


def judge_candidate_text(
    plan: FrozenTextPlan, reads: TextReads, *, candidate_sha256: str, quorum: int
) -> TextEvidence:
    outcome, reason = TextOutcome.UNVERIFIED, "text_candidate_binding_mismatch"
    if reads.sha256 == candidate_sha256:
        if plan.problem or not plan.obligations or any(not x.has_scope for x in plan.obligations):
            reason = plan.problem or "text_scope_unverified"
        elif reads.size is None or any(
            x.region is not None and not _inside(x.region, (0, 0, *reads.size))
            for x in plan.obligations
        ):
            reason = "text_frame_unverified"
        elif type(quorum) is not int or quorum < 1:
            reason = "text_quorum_not_met"
        else:
            votes = [_judge_row(row, plan) for row in reads.rows]
            if any(extra for _, extra in votes):
                reason = "text_extra_content"
            elif not votes and reads.problems:
                reason = reads.problems[0]
            else:
                outcome, reason = _vote_outcome([vote for vote, _ in votes], quorum)
    return TextEvidence(
        candidate_sha256, plan.sha256, outcome, reason, tuple(row.identity for row in reads.rows)
    )


@dataclass(frozen=True, slots=True)
class TextInventory:
    source_sha256: str
    mask_sha256: str | None
    inventory_sha256: str
    size: Size | None
    status: str
    problems: tuple[str, ...]
    marks: tuple[tuple[TextMark, MarkScope], ...] = ()


def box_scopes(boxes: Sequence[Box], mask_png: bytes, size: Size) -> tuple[MarkScope, ...]:
    """Each box's place against the support mask: wholly outside, wholly inside or overlapping.

    Shared by the text and the non-text inventory (decision 840), so both halves classify a mark
    with the same pixel test. ``ValueError``/``OSError`` for a mask that is not this frame's.
    """

    mask = validate_mask_png(mask_png, width=size[0], height=size[1])
    with Image.open(io.BytesIO(mask.png)) as decoded:
        pixels = decoded.convert("L")
        scopes = []
        for box in boxes:
            extrema = pixels.crop(box).getextrema()
            scopes.append(
                MarkScope.OUTSIDE
                if extrema == (0, 0)
                else MarkScope.INSIDE
                if extrema == (255, 255)
                else MarkScope.OVERLAP
            )
    return tuple(scopes)


def freeze_inventory(
    reads: TextReads, *, source_sha256: str, mask_png: bytes | None, quorum: int, max_marks: int
) -> TextInventory:
    mask_sha256 = None if mask_png is None else hashlib.sha256(mask_png).hexdigest()
    problems = set(reads.problems)
    status = "failed"
    rows: tuple[tuple[TextMark, MarkScope], ...] = ()
    if reads.sha256 != source_sha256:
        problems.add("text_source_binding_mismatch")
    elif reads.size is None or mask_png is None:
        problems.add("text_scope_unverified")
    elif len(reads.rows) < quorum or quorum < 1:
        problems.add("text_quorum_not_met")
        if "text_reader_truncated" in problems:
            status = "truncated"
    elif len({row.marks for row in reads.rows}) != 1:
        problems.add(TEXT_READERS_DISAGREE)
    elif not reads.rows[0].marks:
        status = "empty"
        problems.add("text_coverage_unverified")
    elif len(reads.rows[0].marks) > max_marks:
        status = "truncated"
        problems.add("text_inventory_over_bound")
    else:
        try:
            scopes = box_scopes([mark.box for mark in reads.rows[0].marks], mask_png, reads.size)
            rows = tuple(zip(reads.rows[0].marks, scopes, strict=True))
            status = "complete"
        except (ValueError, OSError):
            problems.add("text_frame_unverified")
    digest = _digest_document(
        [
            source_sha256,
            mask_sha256,
            reads.size,
            status,
            [(mark.text, mark.box, scope) for mark, scope in rows],
        ]
    )
    return TextInventory(
        source_sha256, mask_sha256, digest, reads.size, status, tuple(sorted(problems)), rows
    )


def judge_inventory(
    inventory: TextInventory,
    reads: TextReads,
    *,
    source_sha256: str,
    mask_sha256: str | None,
    candidate_sha256: str,
    quorum: int,
) -> tuple[TextOutcome, str, int]:
    if (
        inventory.status != "complete"
        or inventory.size != reads.size
        or inventory.source_sha256 != source_sha256
        or inventory.mask_sha256 != mask_sha256
        or reads.sha256 != candidate_sha256
        or quorum < 1
    ):
        return TextOutcome.UNVERIFIED, "text_inventory_unverified", 0
    checks: list[tuple[TextOutcome, str]] = []
    advisory = 0
    for mark, scope in inventory.marks:
        if not isinstance(scope, MarkScope):
            return TextOutcome.UNVERIFIED, "text_scope_unverified", advisory
        votes = []
        for row in reads.rows:
            if any(item.text == mark.text and _inside(item.box, mark.box) for item in row.marks):
                votes.append(TextOutcome.PASSED)
            elif row.marks:
                votes.append(TextOutcome.FAILED)
        outcome, reason = _vote_outcome(votes, quorum)
        if scope is MarkScope.OUTSIDE:
            checks.append((outcome, reason))
        elif outcome is not TextOutcome.PASSED:
            advisory += 1
    for status in (TextOutcome.FAILED, TextOutcome.UNVERIFIED):
        for outcome, reason in checks:
            if outcome is status:
                return outcome, reason, advisory
    return TextOutcome.PASSED, "text_inventory_matched", advisory


class _ShadowOwner:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.thread_id = threading.get_ident()
        self.tasks: set[asyncio.Task[Any]] = set()
        self.observations: dict[asyncio.Task[Any], float] = {}
        self.closed = False

    def submit[T](
        self, work: Callable[[], Coroutine[Any, Any, T]], *, observation_budget: float | None = None
    ) -> Future[T]:
        result: Future[T] = Future()

        def start() -> None:
            if self.closed:
                result.cancel()
                return
            task = self.loop.create_task(work())
            self.tasks.add(task)
            if observation_budget is not None:
                self.observations[task] = observation_budget

            def finished(completed: asyncio.Task[T]) -> None:
                self.tasks.discard(completed)
                self.observations.pop(completed, None)
                if completed.cancelled():
                    result.cancel()
                else:
                    error = completed.exception()
                    if not result.done():
                        if error is None:
                            result.set_result(completed.result())
                        else:
                            result.set_exception(error)

            task.add_done_callback(finished)

        if threading.get_ident() == self.thread_id:
            start()
        else:
            self.loop.call_soon_threadsafe(start)
        return result

    async def finish_observations(self) -> None:
        if self.observations:
            await asyncio.wait(self.observations, timeout=max(self.observations.values()))

    def cancel(self) -> tuple[asyncio.Task[Any], ...]:
        self.closed = True
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        return tasks


async def _drain_shadow(tasks: tuple[asyncio.Task[Any], ...]) -> None:
    await asyncio.gather(*tasks, return_exceptions=True)


_shadow_owner: ContextVar[_ShadowOwner | None] = ContextVar("text_mark_shadow_owner", default=None)


@asynccontextmanager
async def own_text_mark_shadow() -> AsyncIterator[_ShadowOwner]:
    owner = _ShadowOwner()
    token = _shadow_owner.set(owner)
    try:
        yield owner
    finally:
        _shadow_owner.reset(token)
        tasks = owner.cancel()
        if tasks:
            await wait_non_abandonable_task(asyncio.create_task(_drain_shadow(tasks)))


@dataclass(frozen=True, slots=True)
class ShadowSource:
    reads: Future[TextReads]
    source_sha256: str
    mask: bytes | None
    # Decision 840: the non-text inventory of the same source bytes (an enabled inventory only).
    marks: Future[MarkSourceReading] | None = None
    source: ImagePayload | None = None
    # The job's own end, which also bounds the report-only compare of ``shadow``.
    deadline_monotonic: float | None = None


_TEXT_TO_MARK = {
    TextOutcome.PASSED: SourceMarkOutcome.PASSED,
    TextOutcome.FAILED: SourceMarkOutcome.FAILED,
    TextOutcome.UNVERIFIED: SourceMarkOutcome.UNVERIFIED,
}


def _wait[T](future: Future[T], timeout: float) -> T | None:
    """A thread-side wait on a job-owned future: None when it failed, was cancelled or expired."""

    try:
        return future.result(timeout=bounded_wait(max(0.0, timeout)))
    except (Exception, CancelledError):
        return None


@dataclass(frozen=True, slots=True)
class TextMarkShadow:
    """Source-mark evidence of one route: report-only (``shadow``) or gating (``enforce``).

    The text half reads the OCR readers; the non-text half is the ``mark_inventory`` capability
    (decision 840) when it is enabled. Under ``enforce`` nothing is logged after the decision:
    ``enforce_record`` builds the record the result gate reads, in the pipeline's worker thread.
    """

    checker: CandidateTextChecker | None
    max_marks: int
    inventory: MarkInventoryCapability | None = None
    enforce: bool = False

    @property
    def quorum(self) -> int:
        settings = None if self.checker is None else self.checker.settings
        return 0 if settings is None else settings.min_agreeing_readers or 0

    @property
    def read_budget(self) -> float:
        readers = () if self.checker is None else self.checker.settings.readers
        return max((reader.total_deadline_seconds for reader in readers), default=0.0)

    async def _read(self, image: ImagePayload) -> TextReads:
        checker = self.checker
        if checker is None or not checker.settings.readers:
            return TextReads(image.descriptor.sha256, None, (), ("text_reader_unavailable",))
        budget = self.read_budget
        # Shadow is report-only and has no independent authority for a paid request.
        try:
            async with asyncio.timeout(budget):
                return await checker.read(
                    image.data, deadline_monotonic=time.monotonic() + budget, allow_cloud=False
                )
        except TimeoutError:
            return TextReads(image.descriptor.sha256, None, (), ("text_shadow_deadline",))

    def start(self, source: ImagePayload, mask: bytes | None) -> ShadowSource | None:
        owner = _shadow_owner.get()
        if owner is None:
            return None
        return ShadowSource(
            owner.submit(lambda: self._read(source)), source.descriptor.sha256, mask
        )

    def with_marks(
        self,
        job_id: str,
        source: ShadowSource,
        image: ImagePayload,
        *,
        deadline_monotonic: float | None,
    ) -> ShadowSource:
        """Start the non-text inventory of ``image`` beside the editor call (once per source).

        Without an enabled inventory, a job owner or bytes equal to the text read, nothing starts
        (the enforce record then runs the inventory itself or stays unverified).
        """

        inventory = self.inventory
        owner = _shadow_owner.get()
        if (
            inventory is None
            or owner is None
            or source.source_sha256 != image.descriptor.sha256
            or (source.marks is not None and source.source is not None)
        ):
            return source

        async def run() -> MarkSourceReading:
            return await asyncio.to_thread(
                inventory.inventory, job_id, image, deadline_monotonic=deadline_monotonic
            )

        return replace(
            source,
            marks=owner.submit(run),
            source=image,
            deadline_monotonic=deadline_monotonic,
        )

    def observe(
        self,
        job_id: str,
        source: ShadowSource,
        candidate: ImagePayload | None,
        source_sha256: str | None,
        candidate_sha256: str | None,
    ) -> None:
        owner = _shadow_owner.get()
        if owner is None or self.enforce:
            # Under enforce the gate reads ``enforce_record``; nothing is observed afterwards.
            return
        owner.submit(
            lambda: self._observe(job_id, source, candidate, source_sha256, candidate_sha256),
            # The non-text compare follows the candidate read (one call deadline more).
            observation_budget=self.read_budget
            + (0.0 if self.inventory is None else self.inventory.timeout_seconds),
        )

    async def _observe(
        self,
        job_id: str,
        source: ShadowSource,
        candidate: ImagePayload | None,
        source_sha256: str | None,
        candidate_sha256: str | None,
    ) -> None:
        try:
            source_reads = await asyncio.wrap_future(source.reads)
        except Exception:
            source_reads = TextReads(source.source_sha256, None, (), ("text_source_read_failed",))
        inventory = freeze_inventory(
            source_reads,
            source_sha256=source.source_sha256,
            mask_png=source.mask,
            quorum=self.quorum,
            max_marks=self.max_marks,
        )
        try:
            reads = (
                await self._read(candidate)
                if candidate is not None and inventory.status == "complete"
                else None
            )
        except asyncio.CancelledError:
            self._log(job_id, inventory, None, source_sha256, candidate_sha256)
            raise
        non_text = None
        capability = self.inventory
        if capability is not None and source.marks is not None and source.source is not None:
            # Report-only (decision 840): the non-text half is measured, never gating here.
            try:
                reading = await asyncio.wrap_future(source.marks)
                end = time.monotonic() + capability.timeout_seconds
                if source.deadline_monotonic is not None:
                    end = min(end, source.deadline_monotonic)
                non_text = await asyncio.to_thread(
                    capability.judge_candidate,
                    job_id,
                    reading,
                    source=source.source,
                    mask_png=source.mask,
                    candidate=candidate,
                    deadline_monotonic=end,
                )
            except asyncio.CancelledError:
                self._log(job_id, inventory, reads, source_sha256, candidate_sha256)
                raise
            except Exception:
                non_text = None
        self._log(job_id, inventory, reads, source_sha256, candidate_sha256, non_text)

    def enforce_record(
        self,
        job_id: str,
        source: ShadowSource | None,
        candidate: ImagePayload | None,
        *,
        source_sha256: str,
        candidate_sha256: str,
        deadline_monotonic: float | None,
    ) -> SourceMarkRecord:
        """The ``source-marks/1`` record of one gated candidate (decision 840; worker thread).

        Every wait is bounded by the job deadline and the half's own budget; any gap is that
        half's ``unverified`` and never raises. Called only from the pipeline's worker thread,
        never from the owner's event loop (it blocks on job-owned futures).
        """

        from image_correction.mark_inventory import MarkSourceReading, NonTextVerdict

        owner = _shadow_owner.get()

        def remaining(budget: float) -> float:
            left = budget if deadline_monotonic is None else deadline_monotonic - time.monotonic()
            return min(budget, left)

        bound = (
            source is not None
            and source.source_sha256 == source_sha256
            and candidate is not None
            and candidate.descriptor.sha256 == candidate_sha256
            and owner is not None
            and owner.thread_id != threading.get_ident()
        )
        # Text half: the source read started before dispatch, then one candidate read.
        text_inventory: TextInventory | None = None
        text_outcome, text_reason, text_advisory = (
            TextOutcome.UNVERIFIED,
            "text_source_unavailable",
            0,
        )
        if bound:
            assert source is not None and candidate is not None and owner is not None
            source_reads = _wait(source.reads, remaining(self.read_budget))
            if source_reads is None:
                source_reads = TextReads(source_sha256, None, (), ("text_source_read_failed",))
            text_inventory = freeze_inventory(
                source_reads,
                source_sha256=source_sha256,
                mask_png=source.mask,
                quorum=self.quorum,
                max_marks=self.max_marks,
            )
            text_reason = "text_inventory_unverified"
            if text_inventory.status == "complete":
                image = candidate
                reads = _wait(owner.submit(lambda: self._read(image)), remaining(self.read_budget))
                if reads is not None:
                    text_outcome, text_reason, text_advisory = judge_inventory(
                        text_inventory,
                        reads,
                        source_sha256=source_sha256,
                        mask_sha256=text_inventory.mask_sha256,
                        candidate_sha256=candidate_sha256,
                        quorum=self.quorum,
                    )
            else:
                text_reason = next(iter(text_inventory.problems), text_reason)
        # Non-text half: the inventory started beside the editor (or now), then one compare.
        non_text = NonTextVerdict(
            SourceMarkOutcome.UNVERIFIED, "mark_inventory_not_configured", 0, None, 0
        )
        capability = self.inventory
        if capability is not None:
            non_text = NonTextVerdict(
                SourceMarkOutcome.UNVERIFIED, "mark_source_unavailable", 0, None, 0
            )
            image_source = None if source is None else source.source
            if bound and image_source is not None:
                assert source is not None
                if source.marks is None:
                    reading = capability.inventory(
                        job_id, image_source, deadline_monotonic=deadline_monotonic
                    )
                else:
                    # Never a second inventory call: an unfinished one is this half's expiry.
                    waited = _wait(source.marks, remaining(capability.timeout_seconds))
                    reading = waited or MarkSourceReading(
                        source_sha256,
                        (image_source.descriptor.size.width, image_source.descriptor.size.height),
                        "failed",
                        "mark_inventory_deadline_expired",
                    )
                non_text = capability.judge_candidate(
                    job_id,
                    reading,
                    source=image_source,
                    mask_png=source.mask,
                    candidate=candidate,
                    deadline_monotonic=deadline_monotonic,
                )
        text_mark = _TEXT_TO_MARK[text_outcome]
        record = SourceMarkRecord(
            outcome=combine_outcomes(text_mark, non_text.outcome),
            source_sha256=source_sha256,
            candidate_sha256=candidate_sha256,
            text_outcome=text_mark,
            text_reason=text_reason,
            non_text_outcome=non_text.outcome,
            non_text_reason=non_text.reason,
            in_scope_changed=text_advisory + non_text.advisory,
            text_inventory_sha256=None
            if text_inventory is None
            else text_inventory.inventory_sha256,
            non_text_inventory_sha256=non_text.inventory_sha256,
            non_text_cloud_job_sha256=non_text.cloud_job_sha256,
            non_text_compare_sha256=non_text.compare_sha256,
            non_text_calls=non_text.calls,
        )
        _LOGGER.info(
            "source_mark_enforce %s",
            json.dumps({"job_id": job_id, **record.model_dump(mode="json")}, sort_keys=True),
        )
        return record

    def _log(
        self,
        job_id: str,
        inventory: TextInventory,
        reads: TextReads | None,
        source_sha256: str | None,
        candidate_sha256: str | None,
        non_text: NonTextVerdict | None = None,
    ) -> None:
        if reads is None or source_sha256 is None or candidate_sha256 is None:
            outcome, reason, advisory = TextOutcome.UNVERIFIED, "text_candidate_unavailable", 0
        else:
            outcome, reason, advisory = judge_inventory(
                inventory,
                reads,
                source_sha256=source_sha256,
                mask_sha256=inventory.mask_sha256,
                candidate_sha256=candidate_sha256,
                quorum=self.quorum,
            )
        scopes = Counter(scope.value for _, scope in inventory.marks)
        _LOGGER.info(
            "source_mark_shadow %s",
            json.dumps(
                {
                    "schema": "text-mark-shadow/1",
                    "job_id": job_id,
                    "source_sha256": inventory.source_sha256,
                    "inventory_sha256": inventory.inventory_sha256,
                    "mask_sha256": inventory.mask_sha256,
                    "candidate_sha256": candidate_sha256,
                    "inventory_status": inventory.status,
                    "mark_count": len(inventory.marks),
                    "scopes": dict(scopes),
                    "all_marks_boxed": inventory.status == "complete",
                    "frame_bound": reads is not None
                    and inventory.size is not None
                    and inventory.size == reads.size,
                    "shadow_outcome": outcome.value,
                    "reason": reason,
                    "source_problems": inventory.problems,
                    "candidate_problems": () if reads is None else reads.problems,
                    "advisory_count": advisory,
                    "non_text_authority": "unverified" if non_text is None else "shadow",
                    **(
                        {}
                        if non_text is None
                        else {
                            "non_text_outcome": non_text.outcome.value,
                            "non_text_reason": non_text.reason,
                            "non_text_advisory_count": non_text.advisory,
                            "non_text_inventory_sha256": non_text.inventory_sha256,
                            "non_text_calls": non_text.calls,
                            **(
                                {
                                    "non_text_cloud_job_sha256": non_text.cloud_job_sha256,
                                    "non_text_compare_sha256": non_text.compare_sha256,
                                }
                                if non_text.cloud_job_sha256 is not None
                                else {}
                            ),
                        }
                    ),
                },
                sort_keys=True,
            ),
        )


def text_shadow_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    mark_judge: MarkJudge | None = None,
    mark_scope: Callable[[], MarkJobScope] | None = None,
) -> TextMarkShadow | None:
    """The route's source-mark evidence: ``None`` under ``off``; report-only or gating else.

    ``mark_judge`` replaces the configured local VLM of an enabled inventory only in labelled
    tests. ``mark_scope`` states the job a cloud inventory may be paid for. It is asked only when
    the profile names a cloud provider; without it that inventory makes no call.
    """

    from image_correction.mark_inventory import mark_inventory_from_settings

    correction = resolved.settings.correction
    if correction is None or correction.source_marks.mode == "off":
        return None
    marks = correction.source_marks
    bound = marks.max_marks
    assert bound is not None
    return TextMarkShadow(
        candidate_text_from_settings(resolved),
        bound,
        inventory=mark_inventory_from_settings(resolved, judge=mark_judge, scope=mark_scope),
        enforce=marks.mode == "enforce",
    )
