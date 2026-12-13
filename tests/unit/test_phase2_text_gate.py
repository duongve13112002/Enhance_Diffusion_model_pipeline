"""R-261/R-262 text-only gate acceptance with synthetic input."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageDraw
from pydantic import ValidationError

from image_correction import candidate_text
from image_correction.candidate_text import (
    Box,
    CandidateTextChecker,
    FrozenTextPlan,
    MarkScope,
    ReviewedTextScope,
    ScopedText,
    TextMark,
    TextMarkShadow,
    TextOutcome,
    TextRead,
    TextReads,
    bind_reviewed_text_scope,
    freeze_inventory,
    freeze_text_plan,
    judge_candidate_text,
    judge_inventory,
    own_text_mark_shadow,
)
from image_correction.config import RuntimeSettings, TextVerificationSettings
from image_correction.contracts import ImageSize
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.generation_pipeline import _restrict_text_status
from image_correction.masking import encode_binary_mask
from image_correction.ocr_client import OcrClientError
from image_correction.ocr_contracts import (
    OcrImageResult,
    OcrLine,
    OcrModelObservation,
    OcrResponse,
    OcrSize,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.text_check import TextExpectation
from tests.config_factories import text_reader_payload, text_verification_payload
from tests.support.tracked_profiles import SOURCE_MARKS_SHADOW_OVERLAY, is_partial_overlay
from tests.unit import test_correction_pipeline as correction
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, tags_ledger
from tests.unit.test_generation_correction_stage import ACTOR, StubCorrector, corrected, run_job
from tests.unit.test_generation_jobs_api import (
    ROUTE_PREFIX,
    build_app,
    client_for,
    make_service,
    post,
)
from tests.unit.test_generation_pipeline_failures import manual_settings
from tests.unit.test_text_expectations import removal, trusted_ledger, written

SIZE = (20, 10)
IN: Box = (2, 2, 5, 5)
OUT: Box = (14, 2, 17, 5)
TARGET: Box = (0, 0, 10, 10)
SOURCE = "a" * 64
CANDIDATE = "b" * 64
PLAN = "c" * 64


def test_slow_shadow_cannot_spend_the_editor_deadline(monkeypatch) -> None:
    clock = [0.0]
    checker = CandidateTextChecker(settings(), lambda: ())

    async def slow(data: bytes, **_options: object) -> TextReads:
        clock[0] = 2.0
        return TextReads(hashlib.sha256(data).hexdigest(), (4, 3), ())

    monkeypatch.setattr(checker, "read", slow)

    def run(shadow: TextMarkShadow | None):
        clock[0] = 0.0
        return CorrectionPipeline(
            editor=lambda *_: correction.editor_result(),
            technical_verifier=lambda *_: correction.technical_report(),
            visual_verifier=lambda *_, **_kwargs: correction.visual_report(),
            preservation=correction.NATIVE_ONLY_PRESERVATION,
            monotonic=lambda: clock[0],
            timing_clock=lambda: clock[0],
            text_mark_shadow=shadow,
        ).run(correction.pipeline_input(deadline=1.0))

    off = run(None)
    shadow = run(TextMarkShadow(checker, 8))
    assert shadow.status == off.status == PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert shadow.model_dump_json() == off.model_dump_json()


def test_handoff_rebinds_only_the_reviewed_requirement_region() -> None:
    plan = FrozenTextPlan(
        (ScopedText(TextExpectation("present", "CLOSED"), ("q1",), None, False, True),),
        PLAN,
        "text_scope_unverified",
    )
    bound = bind_reviewed_text_scope(plan, {"q1": TARGET})
    assert bound.problem is None and bound.obligations[0].region == TARGET
    unrelated = bind_reviewed_text_scope(plan, {"CLOSED": TARGET})
    assert unrelated.problem == "text_scope_unverified"


def settings(*ids: str, mode: str = "strict", quorum: int = 1) -> TextVerificationSettings:
    return TextVerificationSettings.model_validate(
        text_verification_payload(
            default_mode=mode,
            min_agreeing_readers=quorum,
            readers=[
                text_reader_payload(reader_id, endpoints=[{"url": f"http://127.0.0.1:{8095 + i}"}])
                for i, reader_id in enumerate(ids or ("vlm",))
            ],
        )
    )


def subject(size: tuple[int, int] = SIZE, mode: str = "RGB", orientation: int = 1) -> bytes:
    image = Image.new(mode, size)
    exif = image.getexif()
    exif[274] = orientation
    with io.BytesIO() as buffer:
        image.save(buffer, format="PNG", exif=exif)
        return buffer.getvalue()


def mask(size: tuple[int, int] = SIZE) -> bytes:
    image = Image.new("L", size)
    ImageDraw.Draw(image).rectangle((0, 0, 9, size[1] - 1), fill=255)
    return encode_binary_mask(image)


@dataclass
class Reader:
    reader_id: str = "vlm"
    text: str | None = "SALE"
    box: Box | None = IN
    stale: bool = False
    truncated: bool = False
    reduced: bool = False
    refusal: str | None = None
    calls: int = 0

    async def read_bound(self, data: bytes, *, deadline_monotonic: float) -> OcrResponse:
        self.calls += 1
        if self.refusal is not None:
            raise OcrClientError(self.refusal)
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
        size = OcrSize(width=width, height=height)
        observed = self.reader_id != "surya"
        lines = (
            ()
            if self.text is None
            else (
                OcrLine(
                    text=self.text,
                    plain_text=self.text,
                    confidence=None,
                    box=self.box,
                    polygon=None,
                ),
            )
        )
        return OcrResponse(
            schema_="ocr-v2" if observed else "ocr-v1",
            model="declared-model",
            reader=self.reader_id,
            identity_sha256="4" * 64,
            results=(
                OcrImageResult(
                    index=0,
                    image_size=size,
                    reader_input_size=OcrSize(width=width - 1, height=height)
                    if self.reduced
                    else size,
                    coordinate_frame="stored_pixels",
                    text=self.text or "",
                    plain_text=self.text or "",
                    lines=lines,
                    complete=not self.truncated,
                    truncated=self.truncated,
                    malformed_rows=0,
                    observation=OcrModelObservation(
                        source_sha256=SOURCE if self.stale else hashlib.sha256(data).hexdigest(),
                        status="matched",
                        model="observed-model",
                    )
                    if observed
                    else None,
                ),
            ),
        )


def check_read(*readers: Reader, data: bytes | None = None, quorum: int = 1) -> TextReads:
    checker = CandidateTextChecker(
        settings(*dict.fromkeys(reader.reader_id for reader in readers), quorum=quorum),
        lambda: readers,
        cloud_authorized=True,
    )
    return asyncio.run(checker.read(data or subject(), deadline_monotonic=60.0, allow_cloud=True))


def read_rows(*marks: TextMark, digest: str = CANDIDATE) -> TextReads:
    return TextReads(digest, SIZE, (TextRead("reader-one", marks),))


def scoped(kind: str, text: str | None, *, strict: bool = True) -> ScopedText:
    return ScopedText(TextExpectation(kind, text), ("req-edit",), TARGET, False, strict)


def verdict(reads: TextReads, *obligations: ScopedText, quorum: int = 1) -> TextOutcome:
    return judge_candidate_text(
        FrozenTextPlan(obligations, PLAN, None), reads, candidate_sha256=reads.sha256, quorum=quorum
    ).outcome


@pytest.mark.asyncio
async def test_explicit_expected_text_never_not_checked(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    try:
        async with client_for(build_app(service)) as client:
            result = await post(
                client,
                {"prompt": "A sign reading SALE", "expected_text": ["SALE"], "text_check": "off"},
            )
        assert result.json() == {"error": "expected_text_requires_text_check"}
        assert stages.names() == []
    finally:
        await service.aclose()


def test_profile_required_fields_and_refusals_for_source_marks() -> None:
    raw = yaml.safe_load(Path("configs/dev.yaml").read_text(encoding="utf-8"))
    off = {"enabled": False}
    assert raw["correction"].pop("source_marks") == {"mode": "off", "mark_inventory": off}
    with pytest.raises(ValidationError, match="source_marks"):
        RuntimeSettings.model_validate(raw)
    raw["correction"]["source_marks"] = {}
    with pytest.raises(ValidationError, match=r"source_marks\.mode"):
        RuntimeSettings.model_validate(raw)
    raw["correction"]["source_marks"] = {"mode": "enforce"}
    with pytest.raises(ValidationError, match="mark_inventory must be declared explicitly"):
        RuntimeSettings.model_validate(raw)
    # Decision 840: enforce loads only with an enabled mark inventory (test_mark_inventory.py
    # loads the enabled overlay); a disabled one keeps the refusal.
    raw["correction"]["source_marks"] = {"mode": "enforce", "max_marks": 8, "mark_inventory": off}
    with pytest.raises(ValidationError, match="source_marks_inventory_authority_required"):
        RuntimeSettings.model_validate(raw)
    with pytest.raises(ValidationError, match="shadow requires max_marks"):
        raw["correction"]["source_marks"] = {"mode": "shadow", "mark_inventory": off}
        RuntimeSettings.model_validate(raw)
    raw["correction"]["source_marks"]["max_marks"] = 0
    with pytest.raises(ValidationError, match=r"source_marks\.max_marks"):
        RuntimeSettings.model_validate(raw)
    path = Path("configs/overlays") / SOURCE_MARKS_SHADOW_OVERLAY
    assert is_partial_overlay(path.as_posix())
    overlay = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["correction"].update(overlay["correction"])
    raw["text_verification"] = overlay["text_verification"]
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.correction is not None and loaded.correction.source_marks.mode == "shadow"
    assert (
        loaded.correction.source_marks.max_marks
        == overlay["correction"]["source_marks"]["max_marks"]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("shown", "state", "reason"),
    [
        ("horse", "completed", "text_matched"),
        ("mare", "not_completed", "text_mismatch"),
        (None, "needs_review", "text_quorum_not_met"),
    ],
)
async def test_generation_admits_and_decides_requested_text(
    tmp_path: Path,
    shown: str | None,
    state: str,
    reason: str,
) -> None:
    reader = Reader(text=shown)
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    service, _, _ = make_service(tmp_path, text_checker=checker)
    try:
        async with client_for(build_app(service)) as client:
            created = await post(
                client, {"prompt": PROMPT_TAGS, "expected_text": ["horse"], "n": 1}
            )
            assert created.status_code == 202, created.json()
            await service.wait_idle()
            job = (await client.get(f"{ROUTE_PREFIX}/{created.json()['job_id']}")).json()
        assert job["state"] == state, job["record"].get("failure")
        receipts = job["record"]["candidate_text"]["candidates"]
        assert len(receipts) == reader.calls == 1
        assert next(iter(receipts.values()))["reason"] == reason
        assert bool(job["record"].get("pass_proof")) == (state == "completed")
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_text_deadline_starts_after_visual_acceptance(tmp_path: Path, monkeypatch) -> None:
    clock = [time.monotonic()]
    reader = Reader(text="horse")
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    service, _, _ = make_service(tmp_path, text_checker=checker, monotonic=lambda: clock[0])
    stage = service._stage

    async def advance_after_verification(run, name, seconds, operation, **kwargs):
        result = await stage(run, name, seconds, operation, **kwargs)
        if name == "verification":
            clock[0] += seconds
            assert clock[0] < run.deadline_monotonic
        return result

    monkeypatch.setattr(service, "_stage", advance_after_verification)
    try:
        job = await run_job(service, expected_text=("horse",), n=1)
        assert job.record["result"]["passed"] is True
        assert reader.calls == 1
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["strict", "lenient"])
async def test_explicit_check_without_planner_cannot_pass(
    tmp_path: Path, monkeypatch, mode
) -> None:
    plan_text = candidate_text.plan_text_expectations

    def unavailable_for_text(**kwargs):
        # Remove the text planner input at its boundary while the visual double passes.
        return plan_text(**(kwargs | {"ledger": None}))

    monkeypatch.setattr(candidate_text, "plan_text_expectations", unavailable_for_text)
    reader = Reader()
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    service, _, _ = make_service(tmp_path, text_checker=checker)
    try:
        job = await run_job(service, text_check=mode, n=1)
        assert job.state.value == "needs_review"
        assert job.record["result"]["passed"] is False
        (receipt,) = job.record["candidate_text"]["candidates"].values()
        assert receipt["reason"] == "text_not_checked"
        assert reader.calls == 0
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_off_and_no_request_path_has_zero_reader_calls(tmp_path: Path) -> None:
    def unavailable() -> tuple[Reader, ...]:
        pytest.fail("off path attempted reader construction")

    service, _, _ = make_service(
        tmp_path, text_checker=CandidateTextChecker(settings(mode="off"), unavailable)
    )
    try:
        async with client_for(build_app(service)) as client:
            created = await post(client, {"prompt": PROMPT_TAGS, "n": 1})
            await service.wait_idle()
            job = (await client.get(f"{ROUTE_PREFIX}/{created.json()['job_id']}")).json()
        assert job["record"]["result"]["passed"] is True
        assert "candidate_text" not in job["record"]
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_corrected_image_after_generation_pass_gets_new_text_verdict(
    tmp_path: Path, monkeypatch
) -> None:
    artifact = subject()
    digest = hashlib.sha256(artifact).hexdigest()
    corrector = StubCorrector()
    corrector.echo.update(result_sha256=digest)
    reader = Reader(text="horse")

    async def corrected_bytes(_job: str, requested: str) -> tuple[bytes, str]:
        assert requested == digest
        reader.text = "mare"
        return artifact, "image/png"

    monkeypatch.setattr(corrector, "result_bytes", corrected_bytes)
    service, _, _ = make_service(
        tmp_path,
        settings=corrected(correct_when="always"),
        corrector=corrector,
        text_checker=CandidateTextChecker(settings(), lambda: (reader,)),
    )
    try:
        job = await run_job(service, expected_text=("horse",), n=1)
    finally:
        await service.aclose()
    assert job.state.value == "not_completed"
    assert job.record["corrected_candidate_text"]["candidate_sha256"] == digest
    assert job.record["corrected_candidate_text"]["outcome"] == "failed"
    assert "pass_proof" not in job.record and reader.calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("region_key", "state", "reason", "calls"),
    (
        ("q1", "completed", "text_matched", 1),
        ("horse", "needs_review", "text_scope_unverified", 0),
    ),
)
async def test_generation_terminal_uses_only_id_bound_corrected_text(
    tmp_path: Path, monkeypatch, region_key, state, reason, calls
) -> None:
    artifact = subject()
    digest = hashlib.sha256(artifact).hexdigest()
    reader = Reader(text="horse")
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    plan = FrozenTextPlan(
        (ScopedText(TextExpectation("present", "horse"), ("q1",), None, False, True),),
        PLAN,
        "text_scope_unverified",
    )
    monkeypatch.setattr(checker, "freeze", lambda *args, **kwargs: plan)

    class CorrectorWithReviewedReport(StubCorrector):
        async def correct(self, handoff):
            assert handoff.text_plan_sha256 == plan.sha256
            self.echo.update(
                result_sha256=digest,
                text_scope=ReviewedTextScope(
                    plan_sha256=plan.sha256,
                    source_sha256=handoff.candidate_sha256,
                    candidate_sha256=digest,
                    size=ImageSize(width=SIZE[0], height=SIZE[1]),
                    regions={region_key: TARGET},
                ),
            )
            return await super().correct(handoff)

        async def result_bytes(self, _job, sha256):
            assert sha256 == digest
            return artifact, "image/png"

    service, _, _ = make_service(
        tmp_path,
        settings=corrected(),
        corrector=CorrectorWithReviewedReport(),
        text_checker=checker,
    )
    try:
        job = await run_job(service, expected_text=("horse",), n=1)
    finally:
        await service.aclose()
    assert job.state.value == state, job.record
    assert job.record["corrected_candidate_text"]["reason"] == reason
    assert reader.calls == calls


@pytest.mark.asyncio
async def test_restored_manual_selection_rechecks_text_evidence_without_another_read(
    tmp_path: Path,
) -> None:
    reader = Reader(text="horse")
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    pipeline = manual_settings()
    first, _, store = make_service(tmp_path, settings=pipeline, text_checker=checker)
    try:
        waiting = await run_job(first, expected_text=("horse",), n=1)
        assert waiting.state.value == "awaiting_selection"
        index = waiting.record["ranking"][0]["candidate_index"]
    finally:
        await first.aclose()
    restarted, _, _ = make_service(tmp_path, settings=pipeline, store=store, text_checker=checker)
    try:
        await restarted.start()
        chosen = await restarted.select(ACTOR, waiting.job_id, index)
        assert chosen.state.value == "completed"
        assert chosen.record["pass_proof"]["restored"] is True
        assert reader.calls == 1
    finally:
        await restarted.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [{"text_check": "strict"}, {"expected_text": ("horse",)}])
async def test_restored_explicit_check_refuses_old_null_plan(
    tmp_path: Path, monkeypatch, fields
) -> None:
    reader = Reader()
    checker = CandidateTextChecker(settings(), lambda: (reader,))
    pipeline = manual_settings()
    first, _, store = make_service(tmp_path, settings=pipeline, text_checker=checker)
    with monkeypatch.context() as legacy:
        legacy.setattr(checker, "freeze", lambda *_args, **_kwargs: None)
        try:
            waiting = await run_job(first, n=1, **fields)
            assert waiting.state.value == "awaiting_selection"
            assert waiting.record["candidate_text"] == {"plan_sha256": None, "candidates": {}}
            index = waiting.record["ranking"][0]["candidate_index"]
        finally:
            await first.aclose()
    restarted, _, _ = make_service(tmp_path, settings=pipeline, store=store, text_checker=checker)
    try:
        await restarted.start()
        chosen = await restarted.select(ACTOR, waiting.job_id, index)
        assert chosen.state.value == "needs_review"
        assert chosen.record["result"]["passed"] is False
        assert reader.calls == 0
    finally:
        await restarted.aclose()


def test_requirement_ids_bind_to_their_reviewed_regions() -> None:
    prompt = 'Change the sign from "OPEN" to "CLOSED"'
    ledger = trusted_ledger(prompt, [removal("OPEN"), written("CLOSED")])
    regions = {item.id: TARGET for item in ledger.requirements}
    plan = freeze_text_plan(
        ledger, prompt, (), settings(), mode="strict", global_request_scope=False, regions=regions
    )
    assert plan is not None and plan.problem is None
    assert all(item.region == TARGET for item in plan.obligations)
    reads = read_rows(TextMark("OPEN", OUT), TextMark("CLOSED", IN))
    assert (
        judge_candidate_text(plan, reads, candidate_sha256=CANDIDATE, quorum=1).outcome
        is TextOutcome.PASSED
    )
    missing = freeze_text_plan(
        ledger, prompt, (), settings(), mode="strict", global_request_scope=False, regions={}
    )
    assert missing is not None and missing.problem == "text_scope_unverified"


def test_empty_complete_reading_is_not_proof_of_absence() -> None:
    for kind, text in (("none", None), ("absent", "SALE")):
        assert verdict(check_read(Reader(text=None)), scoped(kind, text)) is TextOutcome.UNVERIFIED


def test_candidate_lines_without_boxes_cannot_satisfy_a_region_obligation() -> None:
    reads = check_read(Reader(box=None))
    assert reads.problems == ("text_geometry_unverified",)
    assert verdict(reads, scoped("present", "SALE")) is TextOutcome.UNVERIFIED


def test_present_text_outside_edit_scope_does_not_satisfy_replacement() -> None:
    obligation = scoped("present", "SALE")
    assert verdict(read_rows(TextMark("SALE", OUT)), obligation) is TextOutcome.UNVERIFIED
    assert verdict(read_rows(TextMark("SALE", IN)), obligation) is TextOutcome.PASSED


def test_old_text_same_text_outside_scope_is_a_keep_not_a_leak() -> None:
    obligations = (scoped("absent", "OPEN"), scoped("present", "CLOSED"))
    assert (
        verdict(read_rows(TextMark("OPEN", OUT), TextMark("CLOSED", IN)), *obligations)
        is TextOutcome.PASSED
    )
    assert (
        verdict(read_rows(TextMark("OPEN", OUT), TextMark("OPEN", IN)), *obligations)
        is TextOutcome.FAILED
    )


@pytest.mark.parametrize("strict", [True, False])
def test_absent_text_substring_is_unverified_in_strict_and_declared_lenient(strict: bool) -> None:
    assert (
        verdict(read_rows(TextMark("PHONE", IN)), scoped("absent", "ONE", strict=strict))
        is TextOutcome.UNVERIFIED
    )
    assert verdict(read_rows(TextMark("营业中", IN)), scoped("absent", "营业")) is (
        TextOutcome.UNVERIFIED
    )


@pytest.mark.parametrize(
    ("expected", "marks", "strict", "outcome", "reason"),
    [
        ("GRAND OPENING", ("GRAND", "OPENING"), True, TextOutcome.PASSED, "text_matched"),
        ("Grand Opening", ("grand", "opening"), False, TextOutcome.PASSED, "text_matched"),
        ("GRAND OPENING", ("OPENING", "GRAND"), True, TextOutcome.FAILED, "text_mismatch"),
        ("SALE", ("SALE 50% OFF",), True, TextOutcome.UNVERIFIED, "text_extra_content"),
        ("SALE", ("SALE", "50% OFF"), True, TextOutcome.UNVERIFIED, "text_extra_content"),
        (
            "GRAND OPENING",
            ("GRAND", "OPENING TODAY"),
            True,
            TextOutcome.UNVERIFIED,
            "text_extra_content",
        ),
    ],
)
def test_present_text_reading_order_and_extra_content(expected, marks, strict, outcome, reason):
    rows = tuple(TextMark(text, (1, 2 * i, 5, 2 * i + 1)) for i, text in enumerate(marks))
    plan = FrozenTextPlan((scoped("present", expected, strict=strict),), PLAN, None)
    evidence = judge_candidate_text(plan, read_rows(*rows), candidate_sha256=CANDIDATE, quorum=1)
    assert (evidence.outcome, evidence.reason) == (outcome, reason)


@pytest.mark.parametrize(
    ("left", "right", "first", "second", "needle"),
    [
        ("GRAND", "OPENING", (1, 1, 4, 3), (1, 4, 6, 7), "GRAND OPENING"),
        ("OPENING", "GRAND", (1, 1, 4, 3), (1, 4, 6, 7), "GRAND  OPENING"),
        ("SA", "LE", IN, (5, 5, 7, 7), "SALE"),
        ("X GRAN", "D Y", (1, 1, 4, 3), (5, 1, 8, 3), "GRAND"),
        ("SA", "L", (1, 1, 3, 3), (1, 4, 3, 6), "SALE"),
    ],
)
def test_absent_split_runs_and_ordered_present_runs(left, right, first, second, needle):
    marks = [TextMark(right, second), TextMark(left, first)]
    if right == "L":
        marks.append(TextMark("E", (1, 7, 3, 9)))
    reads = read_rows(*marks)
    assert verdict(reads, scoped("absent", needle)) is TextOutcome.UNVERIFIED
    present = TextOutcome.PASSED if left == "GRAND" else TextOutcome.FAILED
    assert verdict(reads, scoped("present", needle)) is present


def test_horizontal_marks_follow_ocr_order_in_either_direction() -> None:
    marks = (TextMark("שלום", (5, 2, 8, 5)), TextMark("עולם", (1, 2, 4, 5)))
    obligation = scoped("present", "שלום עולם")
    assert verdict(read_rows(*marks), obligation) is TextOutcome.PASSED
    assert verdict(read_rows(*reversed(marks)), obligation) is TextOutcome.FAILED


def test_additional_expected_marks_and_outside_scope_do_not_count_as_extra() -> None:
    reads = read_rows(TextMark("SALE", IN), TextMark("TODAY", (5, 2, 9, 5)), TextMark("OTHER", OUT))
    assert verdict(reads, scoped("present", "SALE"), scoped("present", "TODAY")) is (
        TextOutcome.PASSED
    )


def test_a_reader_reporting_extra_text_blocks_pass_at_quorum_one() -> None:
    reads = TextReads(
        CANDIDATE,
        SIZE,
        (
            TextRead("clean", (TextMark("SALE", IN),)),
            TextRead("extra", (TextMark("SALE 50% OFF", IN),)),
        ),
    )
    assert verdict(reads, scoped("present", "SALE")) is TextOutcome.UNVERIFIED


def test_absent_does_not_join_disjoint_or_outside_runs_or_reuse_rows() -> None:
    reads = read_rows(TextMark("SA", (0, 0, 2, 2)), TextMark("LE", (7, 7, 9, 9)))
    assert verdict(reads, scoped("absent", "SALE")) is TextOutcome.PASSED
    reads = read_rows(TextMark("SA", IN), TextMark("LE", OUT))
    assert verdict(reads, scoped("absent", "SALE")) is TextOutcome.PASSED
    assert verdict(read_rows(TextMark("A", IN)), scoped("absent", "AA")) is TextOutcome.PASSED


def test_candidate_boundary_overlap_prevents_an_otherwise_matching_vote() -> None:
    reads = read_rows(TextMark("SALE", IN), TextMark("OTHER", (8, 2, 12, 5)))
    assert verdict(reads, scoped("present", "SALE")) is TextOutcome.UNVERIFIED


def test_reviewed_scope_is_refused_for_different_candidate_bytes() -> None:
    plan = FrozenTextPlan(
        (replace(scoped("present", "SALE"), region=None),), PLAN, "text_scope_unverified"
    )
    candidate = subject()
    actual_sha = hashlib.sha256(candidate).hexdigest()
    scope = ReviewedTextScope(
        plan_sha256=PLAN,
        source_sha256=SOURCE,
        candidate_sha256=CANDIDATE,
        size=ImageSize(width=SIZE[0], height=SIZE[1]),
        regions={"req-edit": TARGET},
    )
    assert scope.bind(
        plan, source_sha256=SOURCE, candidate=candidate, candidate_sha256=actual_sha
    ) is (plan)
    actual_scope = scope.model_copy(update={"candidate_sha256": actual_sha})
    bound = actual_scope.bind(
        plan, source_sha256=SOURCE, candidate=candidate, candidate_sha256=actual_sha
    )
    assert bound.problem is None and bound.obligations[0].region == TARGET


@given(
    st.lists(st.text(alphabet="ABxy", min_size=1, max_size=5), min_size=2, max_size=4), st.data()
)
def test_absent_adjacent_runs_are_uncertain_regardless_of_listing(parts, data):
    marks = [TextMark(part, (1, 2 * index, 4, 2 * index + 1)) for index, part in enumerate(parts)]
    reading_order = data.draw(st.permutations(marks))
    separators = data.draw(
        st.lists(st.sampled_from(["", " "]), min_size=len(parts) - 1, max_size=len(parts) - 1)
    )
    needle = "".join(part + sep for part, sep in zip(parts, [*separators, ""], strict=True))
    assert verdict(read_rows(*reading_order), scoped("absent", needle)) is TextOutcome.UNVERIFIED


def test_replacement_containing_old_text_is_excused_only_inside_its_own_run() -> None:
    obligations = (scoped("absent", "OPEN"), scoped("present", "OPEN NOW"))
    assert verdict(read_rows(TextMark("OPEN NOW", IN)), *obligations) is TextOutcome.PASSED
    assert verdict(read_rows(TextMark("REOPEN", IN)), *obligations) is TextOutcome.FAILED
    assert (
        verdict(read_rows(TextMark("OPEN NOW", IN), TextMark("OPEN", (6, 5, 8, 7))), *obligations)
        is TextOutcome.UNVERIFIED
    )


@pytest.mark.parametrize(
    ("shown", "expected"),
    [("\u0405ALE", "SALE"), ("\uff33\uff21\uff2c\uff25", "SALE"), ("Cho", "Chợ")],
)
def test_unicode_homoglyph_fullwidth_and_stripped_accent_do_not_match_asked_text(
    shown: str, expected: str
) -> None:
    assert (
        verdict(read_rows(TextMark(shown, IN)), scoped("present", expected)) is TextOutcome.FAILED
    )


@pytest.mark.parametrize("control", ["\u202e", "\u200b"])
def test_bidi_and_zero_width_in_ocr_output_are_not_dropped_silently(control: str) -> None:
    reads = check_read(Reader(text=f"SA{control}LE"))
    assert reads.problems == ("text_output_controls",)


def test_expected_text_without_ids_has_no_scope_and_is_unverified_unless_global() -> None:
    kwargs = {"regions": {}, "mode": "lenient"}
    edit = freeze_text_plan(
        tags_ledger()[1], PROMPT_TAGS, ("horse",), settings(), global_request_scope=False, **kwargs
    )
    global_ = freeze_text_plan(
        tags_ledger()[1], PROMPT_TAGS, ("horse",), settings(), global_request_scope=True, **kwargs
    )
    assert edit is not None and edit.problem == "text_scope_unverified"
    assert global_ is not None and global_.problem is None and global_.obligations[0].strict


@pytest.mark.parametrize("role", ["raw", "composite", "corrected", "reencoded", "resumed"])
def test_ocr_evidence_bound_to_deliverable_digest(role: str) -> None:
    offered = hashlib.sha256(role.encode()).hexdigest()
    plan = FrozenTextPlan((scoped("present", "SALE"),), PLAN, None)
    result = judge_candidate_text(
        plan, read_rows(TextMark("SALE", IN)), candidate_sha256=offered, quorum=1
    )
    assert result.outcome is TextOutcome.UNVERIFIED
    assert result.reason == "text_candidate_binding_mismatch"
    assert result.obligations_sha256 == PLAN


def test_inventory_bound_to_editor_source_digest_and_mask() -> None:
    source = read_rows(TextMark("SALE", OUT), digest=SOURCE)
    inventory = freeze_inventory(
        source, source_sha256=SOURCE, mask_png=mask(), quorum=1, max_marks=2
    )
    assert inventory.marks == ((TextMark("SALE", OUT), MarkScope.OUTSIDE),)
    reads = read_rows(TextMark("SALE", OUT))
    for wrong_source, wrong_mask in ((CANDIDATE, inventory.mask_sha256), (SOURCE, PLAN)):
        assert (
            judge_inventory(
                inventory,
                reads,
                source_sha256=wrong_source,
                mask_sha256=wrong_mask,
                candidate_sha256=CANDIDATE,
                quorum=1,
            )[0]
            is TextOutcome.UNVERIFIED
        )


def test_frame_transform_exif_resize_outpaint_alpha() -> None:
    assert check_read(Reader(), data=subject(orientation=6)).size is None
    assert check_read(Reader(), data=subject(mode="RGBA")).size is None
    assert check_read(Reader(reduced=True)).problems == ("text_frame_unverified",)
    source = read_rows(TextMark("SALE", OUT), digest=SOURCE)
    inventory = freeze_inventory(
        source, source_sha256=SOURCE, mask_png=mask((21, 10)), quorum=1, max_marks=2
    )
    assert inventory.status == "failed" and "text_frame_unverified" in inventory.problems


def test_boundary_straddling_mark_is_overlap_class() -> None:
    source = read_rows(TextMark("SALE", (8, 2, 12, 5)), digest=SOURCE)
    inventory = freeze_inventory(
        source, source_sha256=SOURCE, mask_png=mask(), quorum=1, max_marks=2
    )
    assert inventory.marks == ((source.rows[0].marks[0], MarkScope.OVERLAP),)


def test_remove_x_keep_y_creates_mandatory_keep_for_y() -> None:
    original = read_rows(TextMark("SALE", IN), TextMark("KEEP", OUT), digest=SOURCE)
    inventory = freeze_inventory(
        original, source_sha256=SOURCE, mask_png=mask(), quorum=1, max_marks=2
    )
    kept = read_rows(TextMark("KEEP", OUT))
    lost = read_rows(TextMark("NEW", IN))
    subject = {
        "source_sha256": SOURCE,
        "mask_sha256": inventory.mask_sha256,
        "candidate_sha256": CANDIDATE,
        "quorum": 1,
    }
    assert judge_inventory(inventory, kept, **subject) == (
        TextOutcome.PASSED,
        "text_inventory_matched",
        1,
    )
    assert judge_inventory(inventory, lost, **subject)[0] is TextOutcome.FAILED


@given(st.sampled_from(FinalResultStatus), st.sampled_from(TextOutcome))
def test_text_verdict_is_monotone_with_existing_gate(
    status: FinalResultStatus, outcome: TextOutcome
) -> None:
    restricted = _restrict_text_status(status, outcome)
    if status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS:
        assert restricted is status
    elif outcome is TextOutcome.FAILED:
        assert restricted is FinalResultStatus.NOT_COMPLETED
    elif outcome is TextOutcome.UNVERIFIED:
        assert restricted is FinalResultStatus.NEEDS_REVIEW
    else:
        assert restricted is status


@pytest.mark.parametrize("quorum", [1, 2])
def test_source_mark_loss_requires_quorum_and_split_is_unverified(quorum: int) -> None:
    source = read_rows(TextMark("SALE", OUT), digest=SOURCE)
    source = replace(source, rows=(*source.rows, TextRead("reader-two", source.rows[0].marks)))
    inventory = freeze_inventory(
        source, source_sha256=SOURCE, mask_png=mask(), quorum=quorum, max_marks=2
    )
    lost = read_rows(TextMark("CLOSED", IN))
    same = TextRead("reader-two", (TextMark("SALE", OUT),))
    kwargs = {
        "source_sha256": SOURCE,
        "mask_sha256": inventory.mask_sha256,
        "candidate_sha256": CANDIDATE,
        "quorum": quorum,
    }
    assert (
        judge_inventory(inventory, replace(lost, rows=(*lost.rows, same)), **kwargs)[0]
        is TextOutcome.UNVERIFIED
    )
    missing = replace(same, marks=lost.rows[0].marks)
    assert (
        judge_inventory(inventory, replace(lost, rows=(*lost.rows, missing)), **kwargs)[0]
        is TextOutcome.FAILED
    )


def test_reader_without_observation_or_stale_receipt_casts_no_vote() -> None:
    native = Reader(reader_id="surya")
    reads = check_read(native, Reader(stale=True))
    assert not reads.rows and native.calls == 0
    assert "text_reader_identity_unverified" in reads.problems
    assert check_read(Reader(), Reader()).problems == ("text_duplicate_reader",)


def test_inventory_truncated_or_over_bound_is_refused_not_clipped() -> None:
    source = read_rows(TextMark("ONE", OUT), TextMark("TWO", IN), digest=SOURCE)
    inventory = freeze_inventory(
        source, source_sha256=SOURCE, mask_png=mask(), quorum=1, max_marks=1
    )
    assert inventory.status == "truncated" and not inventory.marks
    assert check_read(Reader(truncated=True)).problems == ("text_reader_truncated",)


def test_budget_exhausted_or_reader_unavailable_never_lowers_quorum() -> None:
    reads = check_read(
        Reader(), Reader(reader_id="gemini", refusal="reader_budget_exhausted"), quorum=2
    )
    assert reads.problems == ("reader_budget_exhausted",)
    assert verdict(reads, scoped("present", "SALE"), quorum=2) is TextOutcome.UNVERIFIED


@pytest.mark.asyncio
async def test_shadow_awaits_slow_source_after_editor_dispatch_and_judges_candidate(
    monkeypatch, caplog
) -> None:
    checker = CandidateTextChecker(settings(), lambda: ())
    events = []
    candidate_read = threading.Event()
    editor_dispatched = threading.Event()

    async def observed(data: bytes, **_options: object) -> TextReads:
        source = data == correction.SOURCE_BYTES
        if source:
            assert await asyncio.to_thread(editor_dispatched.wait, 2)
        events.append("source" if source else "candidate")
        if not source:
            candidate_read.set()
        return TextReads(
            hashlib.sha256(data).hexdigest(),
            (4, 3),
            (
                TextRead(
                    "reader",
                    (
                        TextMark("SALE", (3, 0, 4, 1))
                        if source
                        else TextMark("OTHER", (0, 0, 1, 1)),
                    ),
                ),
            ),
        )

    def edit(*_args: object):
        events.append("editor")
        editor_dispatched.set()
        return correction.editor_result()

    def visual(*_args: object, **_kwargs: object):
        assert candidate_read.wait(2)
        return correction.visual_report()

    monkeypatch.setattr(checker, "read", observed)
    support = Image.new("L", (4, 3))
    support.putpixel((0, 0), 255)
    work = correction.pipeline_input(deadline=60.0).model_copy(
        update={
            "diagnostic_support_mask_png": encode_binary_mask(support),
        }
    )
    with caplog.at_level("INFO", logger="image_correction.candidate_text"):
        shadow = TextMarkShadow(checker, 8)
        pipeline = CorrectionPipeline(
            editor=edit,
            technical_verifier=lambda *_: correction.technical_report(),
            visual_verifier=visual,
            preservation=correction.NATIVE_ONLY_PRESERVATION,
            monotonic=lambda: 0.0,
            text_mark_shadow=shadow,
        )
        async with own_text_mark_shadow():
            assert work.edit_request is not None
            source = shadow.start(work.edit_request.source, None)
            assert source is not None
            work._text_shadow_source = source
            result = await asyncio.to_thread(pipeline.run, work)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert events == ["editor", "source", "candidate"]
    evidence = json.loads(caplog.messages[-1].removeprefix("source_mark_shadow "))
    assert evidence["shadow_outcome"] == "failed"
    assert evidence["scopes"] == {"outside": 1}
    assert evidence["non_text_authority"] == "unverified"


@pytest.mark.asyncio
async def test_slow_shadow_jobs_drain_independently_on_terminal_and_cancellation(
    monkeypatch,
) -> None:
    entered = [threading.Event(), threading.Event()]
    reader_exited = [asyncio.Event(), asyncio.Event()]
    edit_entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]
    published = [asyncio.Event(), asyncio.Event()]

    async def job(index, *, enabled=True):
        checker = CandidateTextChecker(settings(), lambda: ())

        async def read(_data, *, deadline_monotonic, allow_cloud):
            assert not allow_cloud
            assert deadline_monotonic > time.monotonic()
            entered[index].set()
            try:
                await asyncio.Event().wait()
            finally:
                reader_exited[index].set()

        def edit(*_args):
            edit_entered[index].set()
            assert release[index].wait(3)
            return correction.editor_result()

        monkeypatch.setattr(checker, "read", read)
        pipeline = CorrectionPipeline(
            editor=edit,
            technical_verifier=lambda *_: correction.technical_report(),
            visual_verifier=lambda *_, **_kwargs: correction.visual_report(),
            preservation=correction.NATIVE_ONLY_PRESERVATION,
            monotonic=lambda: 0.0,
            timing_clock=lambda: 0.0,
            text_mark_shadow=TextMarkShadow(checker, 8) if enabled else None,
        )
        async with own_text_mark_shadow():
            from image_correction.resources import run_non_abandonable_thread

            result = await run_non_abandonable_thread(
                pipeline.run, correction.pipeline_input(deadline=1.0)
            )
            published[index].set()
            return result

    async with asyncio.timeout(8):
        first, second = asyncio.create_task(job(0)), asyncio.create_task(job(1))
        try:
            for event in (*entered, *edit_entered):
                assert await asyncio.to_thread(event.wait, 2)
            second.cancel()
            release[1].set()
            with pytest.raises(asyncio.CancelledError):
                await second
            assert reader_exited[1].is_set() and not reader_exited[0].is_set()
            assert not published[1].is_set()
            release[0].set()
            shadow = await first
            assert reader_exited[0].is_set() and published[0].is_set()
            off = await job(0, enabled=False)
            assert shadow.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
            assert shadow.model_dump_json() == off.model_dump_json()
        finally:
            for event in release:
                event.set()
            await asyncio.gather(first, second, return_exceptions=True)


@given(
    st.sampled_from(("present", "absent", "none", "unknown")),
    st.booleans(),
    st.booleans(),
    st.integers(1, 3),
)
def test_text_obligation_grammar_property(
    kind: str, scope_bound: bool, boxed: bool, quorum: int
) -> None:
    item = scoped(kind, None if kind == "none" else "SALE")
    if not scope_bound:
        item = replace(item, region=None)
    reads = read_rows(TextMark("SALE", IN)) if boxed else TextReads(CANDIDATE, SIZE, ())
    outcome = verdict(reads, item, quorum=quorum)
    if outcome is TextOutcome.PASSED:
        assert kind == "present" and scope_bound and boxed and quorum == 1
    if kind == "unknown" or not scope_bound or not boxed or quorum > 1:
        assert outcome is TextOutcome.UNVERIFIED
