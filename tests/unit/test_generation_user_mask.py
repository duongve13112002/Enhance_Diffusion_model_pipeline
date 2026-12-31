"""CPU and mock-contract checks for generation-jobs/2 mask authority."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from generation_leg_rig import FROM_GENERATION, JOB, REFERENCES, LegRig
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import HEIGHT, MASK, SOURCE, WIDTH
from PIL import Image
from pydantic import ValidationError
from test_automatic_mode import disposition

from image_correction.config import GenerationRequestImagesSettings
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.generation_http_client import _encode_submission
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    CorrectionOutcome,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    PlanlessEditOptions,
    PlanOutcome,
    RequestImage,
    RequestMask,
)
from image_correction.image_headers import ImageFrameError
from image_correction.images_edit_endpoint import decode_route_mask
from image_correction.openai_images_editor import encode_route_mask
from image_correction.planning_dispatch import REFUSED_MASK_UNSUPPORTED
from image_correction.requirement_ledger import CoverageVerdict
from image_correction.technical_verifier import outside_user_mask_changes
from image_correction.user_mask import UserMaskError, validate_user_mask
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import ScriptedStages, build_store, make_service
from tests.unit.test_generation_batch_e1_pipeline import edit_settings, request_settings
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_jobs_api import ACTOR, build_app, client_for, limits
from tests.unit.test_generation_request_images import (
    adapter,
    encoded,
    metadata,
    real_app,
    send,
    sha,
)
from tests.unit.test_user_reference_audit import _replies

PNG = "image/png"


def submission(
    source: bytes = SOURCE, mask: bytes = MASK, media: str = PNG
) -> GenerationSubmission:
    return GenerationSubmission(
        PROMPT_TAGS,
        input_image=RequestImage(sha(source), media),
        user_mask=RequestMask(sha(mask), PNG),
    )


def binary_mask(size: tuple[int, int], **options: object) -> bytes:
    mask = Image.new("L", size)
    mask.putpixel((0, 0), 255)
    return encoded(mask, "PNG", **options)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({}, "generation request_images must declare every setting explicitly"),
        ({"outside_user_mask_change": "accept"}, "outside_user_mask_change"),
    ],
)
def test_outside_mask_delivery_policy_refuses_missing_or_unknown_value(
    overrides: dict[str, str], error: str
) -> None:
    payload = request_settings().model_dump(exclude={"outside_user_mask_change"})
    with pytest.raises(ValidationError, match=error):
        GenerationRequestImagesSettings.model_validate({**payload, **overrides})


@pytest.mark.asyncio
async def test_legacy_submission_keeps_wire_bytes_and_request_digest(tmp_path: Path):
    settings = edit_settings(request_images=request_settings())
    service, _, _ = make_service(
        tmp_path, settings=settings, corrector=StubCorrector(), user_mask_pixel_change_threshold=0
    )
    request = replace(submission(), user_mask=None)
    prior_wire = {
        "schema_version": "generation-jobs/2",
        "prompt": PROMPT_TAGS,
        "enhanced_prompt": None,
        "n": None,
        "generator_id": None,
        "seed": None,
        "allow_cloud": None,
        "aspect_ratio": None,
        "size": None,
        "text_check": None,
        "input_image": {"sha256": sha(SOURCE), "media_type": PNG},
        "user_references": None,
    }
    assert (
        _encode_submission(request)
        == json.dumps(prior_wire, ensure_ascii=False, separators=(",", ":")).encode()
    )
    resolved = service.validate_submission(request)
    masked = service.validate_submission(submission())
    legacy_document = masked.document()
    assert legacy_document.pop("user_mask") == {"sha256": sha(MASK), "media_type": PNG}
    assert resolved.sha256() == sha(
        json.dumps(
            legacy_document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    )
    assert resolved.sha256() != masked.sha256()
    await service.aclose()


@pytest.mark.asyncio
async def test_source_mask_uses_rotated_exif_dimensions(tmp_path: Path):
    tags = Image.Exif()
    tags[274] = 6
    source = encoded(Image.new("RGB", (WIDTH, HEIGHT)), "JPEG", exif=tags.tobytes())
    mask = binary_mask((HEIGHT, WIDTH))
    settings = edit_settings(request_images=request_settings())
    corrector = StubCorrector()
    service, _, _ = make_service(
        tmp_path, settings=settings, corrector=corrector, user_mask_pixel_change_threshold=0
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="rotated",
        submission=submission(source, mask, "image/jpeg"),
        images=(source, mask),
    )
    await service.wait_idle()
    settled = await service.get(ACTOR, job.job_id)
    assert (settled.record["user_mask"]["width"], settled.record["user_mask"]["height"]) == (
        HEIGHT,
        WIDTH,
    )
    assert corrector.calls[0].candidate_bytes == source
    await service.aclose()


class PaintDouble(StubCorrector):
    """Correction transport double that offers one byte-exact candidate."""

    def __init__(self, candidate: bytes, planned: bool) -> None:
        super().__init__(state="completed" if planned else "completed_unverified")
        self.data = candidate
        self.echo.update(
            result_sha256=sha(candidate),
            delivered_sha256=sha(candidate),
            delivered_label=(
                {"label": "passed"}
                if planned
                else {"label": "unverified", "reason_codes": ["planning_dispatch_unplanned_mask"]}
            ),
        )

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        assert sha256 == sha(self.data)
        return self.data, PNG


@pytest.mark.asyncio
async def test_v2_upload_reaches_one_masked_editor_call(project_tmp, monkeypatch):
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION,), mask_encoding="binary")
    rig.editor.box = (WIDTH - 1, 0, WIDTH, 1)
    settings = edit_settings(request_images=request_settings())
    stages = ScriptedStages(settings)
    untrusted = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    stages.plan_override = PlanOutcome(untrusted, None, "qwen", "qwen-planner")
    service, _, _ = make_service(
        project_tmp / "generation",
        stages,
        settings=settings,
        corrector=rig.corrector,
        planless_edit=PlanlessEditOptions(from_generation=True, deliver_edit=True),
        user_mask_pixel_change_threshold=0,
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    request = replace(
        submission(),
        prompt=rig.prompt,
        user_references=tuple(RequestImage(item.sha256, item.media_type) for item in REFERENCES),
    )
    try:
        await http.start()
        receipt, _ = await http.submit(
            actor_id=ACTOR,
            idempotency_key="mask-end-to-end",
            submission=request,
            images=(SOURCE, *(item.data for item in REFERENCES), MASK),
        )
        await service.wait_idle()
        job = await service.get(ACTOR, receipt.job_id)
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED, job.record
        ((sent, _),) = rig.editor.calls
        assert sent.native_mask is not None and sent.native_mask.image.data == MASK
        assert tuple(item.image.data for item in sent.references) == tuple(
            item.data for item in REFERENCES
        )
        assert job.record["correction"]["user_mask_comparison"]["changed_pixels"] == 1
        delivered, _ = await http.deliverable_bytes(ACTOR, receipt.job_id)
        with Image.open(io.BytesIO(delivered)) as result, Image.open(io.BytesIO(SOURCE)) as old:
            assert result.getpixel((WIDTH - 1, 0)) != old.getpixel((WIDTH - 1, 0))
    finally:
        await http.aclose()
        await service.aclose()
        await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("planned", [True, False])
@pytest.mark.parametrize("policy", ["deliver_unverified", "refuse"])
async def test_multipart_outside_pixel_controls_delivery(
    tmp_path: Path, planned: bool, policy: str
):
    with Image.open(io.BytesIO(SOURCE)) as candidate:
        candidate.putpixel((1, 0), (255, 0, 0))
        candidate.putpixel((WIDTH - 1, 0), (255, 0, 0))
        edited = encoded(candidate, "PNG")
    corrector = PaintDouble(edited, planned)
    settings = edit_settings(request_images=request_settings(outside_user_mask_change=policy))
    service, _stages, store = make_service(
        tmp_path, settings=settings, corrector=corrector, user_mask_pixel_change_threshold=0
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    try:
        await http.start()
        receipt, created = await http.submit(
            actor_id=ACTOR,
            idempotency_key="outside-pixel",
            submission=submission(),
            images=(SOURCE, MASK),
        )
        assert created
        job_id = receipt.job_id
        await service.wait_idle()
        job = await service.get(ACTOR, job_id)
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED, job.record
        assert job.record["result"]["passed"] is False
        assert "pass_proof" not in job.record
        evidence = job.record["correction"]["user_mask_comparison"]
        assert evidence["changed_pixels"] == 1
        assert evidence["changed_share"] == 1 / (WIDTH * HEIGHT // 2)
        assert evidence["candidate_sha256"] == sha(edited)
        assert store.read_artifact(job_id, "request_mask", 0)[0] == MASK
        assert corrector.calls[0].user_mask == (RequestMask(sha(MASK), PNG), MASK)
        async with client_for(build_app(service)) as client:
            delivery = await client.get(f"/v1/generation/jobs/{job_id}/deliverable")
            assert delivery.status_code == 200
            assert delivery.headers["X-Image-Status"] == "unverified"
            assert "user_mask_outside_change" in delivery.headers["X-Image-Reason-Codes"]
            assert delivery.content == (edited if policy == "deliver_unverified" else SOURCE)
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("without-source", "user_mask_requires_input_image"),
        ("whole-image", "user_mask_conflicts_with_edit_scope"),
        ("size", "mask_geometry_mismatch"),
        ("empty", "mask_empty"),
        ("full", "user_mask_full_canvas"),
        ("substitute", "request_image_digest_mismatch"),
        ("resize", "user_mask_source_resize"),
        ("resume", "input_image_unsupported_with_resume"),
    ],
)
async def test_mask_refusal_creates_no_job(tmp_path: Path, case: str, reason: str):
    settings = edit_settings(
        request_images=request_settings(edit_source_long_side=24 if case == "resize" else None)
    )
    corrector = StubCorrector()
    resume_store = build_store(tmp_path, interruption_policy="resume") if case == "resume" else None
    service, _, store = make_service(
        tmp_path,
        settings=settings,
        corrector=corrector,
        store=resume_store,
        user_mask_pixel_change_threshold=0,
    )
    size = (WIDTH, HEIGHT)
    mask = {
        "size": binary_mask((HEIGHT, WIDTH)),
        "empty": encoded(Image.new("L", size), "PNG"),
        "full": encoded(Image.new("L", size, 255), "PNG"),
    }.get(case, MASK)
    request = submission(mask=mask)
    if case == "without-source":
        request = replace(request, input_image=None)
    elif case == "whole-image":
        request = replace(request, edit_scope="whole_image")
    elif case == "substitute":
        request = replace(request, user_mask=RequestMask("a" * 64, PNG))
    with pytest.raises(GenerationPipelineError) as refusal:
        await service.submit(
            actor_id=ACTOR, idempotency_key="mask", submission=request, images=(SOURCE, mask)
        )
    assert refusal.value.code == reason
    assert store.count_open() == 0
    assert corrector.calls == []
    await service.aclose()


@pytest.mark.asyncio
async def test_multipart_mask_obeys_listener_pixel_limit(tmp_path: Path):
    mask = binary_mask((WIDTH + 1, HEIGHT))
    fields = {
        "prompt": PROMPT_TAGS,
        "input_image": {"sha256": sha(SOURCE), "media_type": PNG},
        "user_mask": {"sha256": sha(mask), "media_type": PNG},
    }
    settings = edit_settings(request_images=request_settings())
    service, _, _ = make_service(
        tmp_path,
        settings=settings,
        corrector=StubCorrector(),
        user_mask_pixel_change_threshold=0,
    )
    api_limit = replace(limits().multipart, max_image_pixels=WIDTH * HEIGHT)
    async with client_for(build_app(service, limits(multipart=api_limit))) as client:
        reply = await send(
            client,
            [metadata(fields), ("input_image", PNG, SOURCE), ("mask", PNG, mask)],
        )
    assert reply.status_code == 413, reply.text
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("declared", "mask_parts", "reason"),
    [
        (True, 0, "request_image_parts_mismatch"),
        (False, 1, "request_image_parts_mismatch"),
        (True, 2, "generation_multipart_invalid"),
    ],
)
async def test_multipart_mask_presence_matches_declaration(
    tmp_path: Path, declared: bool, mask_parts: int, reason: str
):
    fields = {"input_image": {"sha256": sha(SOURCE), "media_type": PNG}}
    if declared:
        fields["user_mask"] = {"sha256": sha(MASK), "media_type": PNG}
    settings = edit_settings(request_images=request_settings())
    service, _, store = make_service(
        tmp_path, settings=settings, corrector=StubCorrector(), user_mask_pixel_change_threshold=0
    )
    parts = [metadata(fields), ("input_image", PNG, SOURCE)] + [("mask", PNG, MASK)] * mask_parts
    async with client_for(build_app(service)) as client:
        reply = await send(client, parts)
    assert reply.status_code >= 400
    assert reply.json()["error"] == reason
    assert store.count_open() == 0
    await service.aclose()


@given(
    width=st.integers(2, 11),
    height=st.integers(2, 11),
    orientation=st.integers(1, 8),
    transparency=st.booleans(),
    wrong_size=st.booleans(),
)
def test_mask_property_checks_geometry_orientation_and_alpha(
    width: int,
    height: int,
    orientation: int,
    transparency: bool,
    wrong_size: bool,
):
    tags = Image.Exif()
    tags[274] = orientation
    size = (width, height)
    if wrong_size:
        size = (width + 1, height)
    png_options = {"transparency": 0} if transparency else {}
    mask = binary_mask(size, exif=tags.tobytes(), **png_options)
    if not wrong_size and orientation == 1 and not transparency:
        assert (
            validate_user_mask(
                mask,
                source_width=width,
                source_height=height,
                max_image_pixels=132,
            ).editable_pixels
            == 1
        )
    else:
        with pytest.raises(UserMaskError):
            validate_user_mask(
                mask,
                source_width=width,
                source_height=height,
                max_image_pixels=132,
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["binary", "openai_alpha", "none"])
async def test_planless_generation_correction_sends_the_bound_mask(
    project_tmp, monkeypatch, encoding
):
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION,), mask_encoding=encoding)
    try:
        ledger = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
        outcome = await rig.correct(ledger=ledger, user_mask=(RequestMask(sha(MASK), PNG), MASK))
        assert outcome.passed is False
        if encoding == "none":
            assert rig.editor.calls == []
            assert rig.artifacts(JOB, CorrectionArtifactKind.UNPLANNED_DISPATCH) == []
            assert REFUSED_MASK_UNSUPPORTED in disposition(rig.store, JOB)["reason_codes"]
            return
        ((request, _instruction),) = rig.editor.calls
        assert request.native_mask is not None
        assert request.native_mask.image.data == MASK
        wire = encode_route_mask(MASK, encoding=encoding, width=WIDTH, height=HEIGHT)
        decoded = decode_route_mask(wire, encoding=encoding, width=WIDTH, height=HEIGHT)
        with Image.open(io.BytesIO(wire)) as sent, Image.open(io.BytesIO(decoded)) as back:
            assert back.getpixel((0, 0)) == 255 and back.getpixel((WIDTH - 1, 0)) == 0
            if encoding == "openai_alpha":
                assert sent.getpixel((0, 0))[3] == 0
                assert sent.getpixel((WIDTH - 1, 0))[3] == 255
        (artifact,) = rig.artifacts(JOB, CorrectionArtifactKind.USER_MASK)
        assert rig.store.read_artifact(artifact.artifact_id) == MASK
    finally:
        await rig.close()


@pytest.mark.asyncio
async def test_planned_mask_uses_planned_authority(project_tmp, monkeypatch):
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION,), replies=_replies)
    try:
        outcome = await rig.correct(user_mask=(RequestMask(sha(MASK), PNG), MASK))
        assert outcome.reason_code == "automatic_authorizer_unavailable"
        assert not outcome.passed
        assert rig.artifacts(JOB, CorrectionArtifactKind.UNPLANNED_DISPATCH) == []
        assert rig.editor.calls == []
    finally:
        await rig.close()


@pytest.mark.asyncio
@given(delta=st.integers(1, 255), threshold=st.integers(0, 254), policy=st.booleans())
async def test_outside_change_property_never_produces_a_pass(delta, threshold, policy):
    source = encoded(Image.new("RGB", (2, 1)), "PNG")
    candidate = Image.new("RGB", (2, 1))
    candidate.putpixel((0, 0), (255, 0, 0))
    candidate.putpixel((1, 0), (0, 0, delta))
    output = encoded(candidate, "PNG")
    mask = binary_mask((2, 1))
    handoff = SimpleNamespace(
        candidate_bytes=source,
        candidate_sha256=sha(source),
        user_mask=(RequestMask(sha(mask), PNG), mask),
    )
    service = SimpleNamespace(
        _settings=SimpleNamespace(
            request_images=request_settings(
                outside_user_mask_change="deliver_unverified" if policy else "refuse",
            )
        ),
        _user_mask_pixel_change_threshold=threshold,
        _edit_receiving_limits=lambda: SimpleNamespace(candidate_max_pixels=2),
    )
    corrector = PaintDouble(output, True)
    outcome = CorrectionOutcome(
        correction_job_id="edited",
        state="completed",
        reason_code=None,
        source_sha256=sha(source),
        ledger_sha256="e" * 64,
        bundle_id=None,
        bundle_sha256=None,
        result_sha256=sha(output),
        cap_reasons=(),
        passed=True,
    )
    part = await GenerationPipelineService._check_user_mask_result(
        service,
        corrector,
        handoff,
        outcome,
        {"status": "corrected"},
        10,
    )
    claim = GenerationPipelineService._correction_claim(outcome, part)
    assert (claim is None) == (delta > threshold)
    assert part["user_mask_comparison"]["changed_pixels"] == int(delta > threshold)
    if delta > threshold:
        assert ("delivered" in part) == policy


def test_result_comparison_refuses_a_candidate_with_an_extra_frame():
    first = Image.new("RGB", (2, 1))
    candidate = encoded(
        first, "PNG", save_all=True, append_images=[Image.new("RGB", (2, 1), "red")]
    )
    with pytest.raises(ImageFrameError):
        outside_user_mask_changes(
            encoded(first, "PNG"),
            candidate,
            binary_mask((2, 1)),
            max_image_pixels=2,
            threshold=0,
        )
