"""R3 batch E1 through the pipeline (labelled doubles, no model): request images, the canvas,
the edit flow, the place label and variant selection.

Fail-closed invariants: a request-image combination this build cannot honour is refused before
any job exists; a user's reference is sent first or the job fails (never skipped); the edit
flow never calls the generator and hands the correction exactly the bytes it adopted; a
reference is never used as a canvas unless the profile says so and no request image competes;
a variant is withheld only with a recorded reason (decisions 346, 349, 351, 352, 357, 384, 467).
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from image_correction.config import (
    GenerationPlaceIdentitySettings,
    GenerationRequestImagesSettings,
    GenerationVariantSelectionSettings,
)
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    RequestImage,
)
from image_correction.generation_request_images import EditSourceEnvelope
from image_correction.references import BindingStrength, ReferenceRole
from image_correction.variant_selection import VariantReading
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, ScriptedJudge
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_pipeline_failures import ACTOR, PAIR, dated, retrieval_setup
from tests.unit.test_generation_retrieval import _keyword_set

State = GenerationJobState
PNG = "image/png"
USER_SIDE = (64, 32)


def png(width: int, height: int, color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def rgba_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", (8, 8), (1, 2, 3, 4)).save(buffer, format="PNG")
    return buffer.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def image(data: bytes, label: str | None = None) -> RequestImage:
    return RequestImage(sha(data), PNG, label)


def request_settings(**changes: Any) -> GenerationRequestImagesSettings:
    values: dict[str, Any] = {
        "edit_source_long_side": None,
        "reference_as_canvas": "off",
        "canvas_roles": (),
        "outside_user_mask_change": "deliver_unverified",
    }
    values.update(changes)
    return GenerationRequestImagesSettings.model_validate(values)


def edit_settings(**changes: Any) -> Any:
    """Correction on (``always``, so the handoff happens) and one candidate by default."""

    base = corrected(correct_when="always")
    return base.model_copy(
        update={"n": base.n.model_copy(update={"default": 1}), "request_images": None, **changes}
    )


def self_hosted(settings: Any) -> ScriptedStages:
    stages = ScriptedStages(settings)
    stages.reference_family = "qwen_image"
    return stages


async def finish(
    service: Any, submission: GenerationSubmission, images: tuple[bytes, ...] = (), key: str = "k"
) -> Any:
    job, created = await service.submit(
        actor_id=ACTOR, idempotency_key=key, submission=submission, images=images
    )
    assert created
    await service.wait_idle()
    return await service.get(ACTOR, job.job_id)


def decoded_size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as opened:
        return opened.size


# --- admission: refused before any job exists -------------------------------------------------


USER = png(*USER_SIDE)
# ``png(48, 24, (10, 200, 10))`` as fixed bytes: frozen digests of other modules cover this image,
# and an encoder's deflate output differs between Pillow builds (Windows 123 bytes, Linux 111).
INPUT = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000030000000180802000000339fe98b0000004249444154"
    "789ccdce310100200cc0b0d273fe45218b1f036b14e4cc1d4a24466224466224466224466224466224"
    "4662244662244662244662244662244662dc0efc1e0183010c07d9b6ab0000000049454e44ae426082"
)


def refusal_cases() -> list[Any]:
    two_refs = tuple(image(png(8 + index, 8)) for index in range(5))
    return [
        pytest.param(
            {"input_image": image(INPUT), "n": 2}, "input_image_n_unsupported", id="input-n-two"
        ),
        pytest.param(
            # E1c: with an input image the limit is the correction's own (4 in the test profile).
            {"input_image": image(INPUT), "user_references": two_refs},
            "user_references_over_limit",
            id="input-and-references-over-correction-limit",
        ),
        pytest.param(
            {"user_references": two_refs}, "user_references_over_limit", id="references-over-limit"
        ),
    ]


@pytest.mark.parametrize(("fields", "code"), refusal_cases())
@pytest.mark.asyncio
async def test_a_request_image_combination_the_build_cannot_honour_is_refused_unjobbed(
    tmp_path: Path, fields: dict[str, Any], code: str
) -> None:
    settings = edit_settings()
    stages = self_hosted(settings)
    service, _, store = make_service(tmp_path, stages, settings=settings, corrector=StubCorrector())
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PROMPT_TAGS, **fields),
            images=(INPUT,) if "input_image" in fields else (USER,) * 5,
        )
    assert refused.value.code == code
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    ("limit", "count", "code"),
    [(2, 2, None), (2, 3, "user_references_over_limit"), (0, 1, "user_references_over_limit")],
    ids=["at-the-limit", "one-over", "limit-zero"],
)
@pytest.mark.asyncio
async def test_the_user_reference_limit_of_an_edit_is_the_profiles_correction_limit(
    tmp_path: Path, limit: int, count: int, code: str | None
) -> None:
    # E1c audit row: the limit is `generation_pipeline.correction.max_reference_images`.
    base = corrected(correct_when="always", max_reference_images=limit)
    settings = base.model_copy(
        update={"n": base.n.model_copy(update={"default": 1}), "request_images": None}
    )
    payloads = tuple(png(8 + index, 8) for index in range(count))
    service, _stages, store = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=StubCorrector()
    )
    submission = GenerationSubmission(
        PROMPT_TAGS,
        input_image=image(INPUT),
        user_references=tuple(image(item) for item in payloads),
    )
    if code is not None:
        with pytest.raises(GenerationPipelineError) as refused:
            await service.submit(
                actor_id=ACTOR,
                idempotency_key="k",
                submission=submission,
                images=(INPUT, *payloads),
            )
        assert refused.value.code == code and store.count_open() == 0
    else:
        job = await finish(service, submission, (INPUT, *payloads))
        assert job.state is State.COMPLETED, job.record
    await service.aclose()


@pytest.mark.asyncio
async def test_input_image_needs_the_correction_stage(tmp_path: Path) -> None:
    settings = pipeline_settings()
    service, stages, store = make_service(tmp_path, self_hosted(settings), settings=settings)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PROMPT_TAGS, n=1, input_image=image(INPUT)),
            images=(INPUT,),
        )
    assert refused.value.code == "input_image_requires_correction"
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_input_image_is_refused_under_the_resume_policy(tmp_path: Path) -> None:
    settings = edit_settings()
    store = build_store(tmp_path, interruption_policy="resume")
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, store=store, corrector=StubCorrector()
    )
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)),
            images=(INPUT,),
        )
    assert refused.value.code == "input_image_unsupported_with_resume"
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_hosted_generator_refuses_user_references(tmp_path: Path) -> None:
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    assert stages.reference_family is None
    service, _, store = make_service(tmp_path, stages, settings=settings)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PROMPT_TAGS, user_references=(image(USER),)),
            images=(USER,),
        )
    assert refused.value.code == "user_references_unsupported_by_generator"
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


# --- user references ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_user_references_lead_the_send_and_the_output_follows_the_first(
    tmp_path: Path,
) -> None:
    settings, stages, _kb = retrieval_setup()
    stages.reference_family = "qwen_image"
    service, _, _ = dated(tmp_path, settings, stages)
    second = png(16, 48, (5, 5, 200))
    job = await finish(
        service,
        GenerationSubmission(
            service._stages.plan_text,
            n=1,
            user_references=(image(USER, "mine"), image(second)),
        ),
        (USER, second),
    )
    assert job.state is State.COMPLETED, job.record
    _call, _prompt, sent = stages.calls["generate_args"][0]
    assert sent[:2] == (USER, second) and len(sent) > 2
    document = job.record["user_references"]
    assert [item["sha256"] for item in document] == [sha(USER), sha(second)]
    assert [item["label_used"] for item in document] == [True, False]
    assert job.record["reference_send"]["sent"][0]["reference_asset_id"].startswith("user-ref-")
    # Acceptance judges the retrieved references only; the user's are never a duty.
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(accepted) == len(sent) - 2
    assert "licence" not in job.record or all(
        "user-ref-" not in str(item) for item in job.record["licence"]
    )
    document = job.record["output_size"]
    assert document["policy"] == "first_reference" and document["applied"] is True
    assert "user-ref-" in str(document["source"])
    width, height = (int(side) for side in document["size"].split("x"))
    assert width / height == pytest.approx(2.0, abs=0.01)
    await service.aclose()


@pytest.mark.parametrize("roster", ["one_user", "two_users_mixed", "two_users_all_shared"])
@pytest.mark.asyncio
async def test_shared_reference_bytes_are_sent_once_per_row_and_judged_as_user_owned(
    tmp_path: Path, roster: str
) -> None:
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    hat_image = png(*USER_SIDE, (5, 5, 200))
    refs = {
        cat: [Ref("cat-1", raw=0.9, width=USER_SIDE[0], height=USER_SIDE[1], data=USER)],
        hat: [Ref("hat-1", raw=0.85, width=USER_SIDE[0], height=USER_SIDE[1], data=hat_image)],
    }
    users: tuple[bytes, ...] = (USER,)
    if roster == "two_users_mixed":
        users += (png(*USER_SIDE, (5, 200, 5)),)
    elif roster == "two_users_all_shared":
        users += (hat_image,)
    settings, stages, _kb = retrieval_setup(refs)
    stages.reference_family = "qwen_image"
    judge = ScriptedJudge()
    stages.judge = judge
    service, _, _ = dated(tmp_path, settings, stages)
    try:
        job = await finish(
            service,
            GenerationSubmission(PAIR, n=1, user_references=tuple(map(image, users))),
            users,
        )
    finally:
        await service.aclose()
    assert job.state is State.COMPLETED, job.record
    _call, _prompt, sent = stages.calls["generate_args"][0]
    assert sent == (*users, USER, hat_image)
    flags = {}
    for call in judge.calls:
        rows = json.loads(call["user_text"])["keywords"]
        for row, attachment in zip(rows, call["images"][1:], strict=True):
            flags[attachment.sha256] = row.get("store_reference")
    assert flags == (
        {sha(USER): None, sha(hat_image): None}
        if roster == "two_users_all_shared"
        else {sha(USER): False, sha(hat_image): True}
    )


@pytest.mark.asyncio
async def test_a_user_reference_the_send_plan_drops_fails_the_job(tmp_path: Path) -> None:
    # The FLUX family drops an image below its minimum side: the user's is never skipped.
    settings = pipeline_settings()
    stages = ScriptedStages(settings)
    stages.reference_family = "flux2"
    tiny = png(8, 8)
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, n=1, user_references=(image(tiny),)),
        (tiny,),
    )
    assert job.state is State.FAILED and job.record["failure"] == "user_reference_unusable"
    assert stages.calls.get("generate_args") is None
    await service.aclose()


# --- the edit flow ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_input_image_is_the_one_candidate_and_no_generator_call_is_made(
    tmp_path: Path,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert stages.calls.get("generate_args") is None
    assert job.record["generation"]["seed_kind"] == "none"
    assert job.record["generation"]["source"] == "input_image"
    assert job.record["prompt"]["lineage"] == {"skipped": "edit_flow"}
    assert "edit_source" in job.record
    assert [item.candidate_bytes for item in corrector.calls] == [INPUT]
    assert corrector.calls[0].candidate_sha256 == sha(INPUT)
    await service.aclose()


@pytest.mark.asyncio
async def test_edit_source_keeps_assigned_references_under_original_decode_bound(
    tmp_path: Path,
) -> None:
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    settings, stages, _ = retrieval_setup(
        {
            cat: [Ref("cat", raw=0.9, width=16, height=8)],
            hat: [Ref("hat", raw=0.85, width=8, height=8)],
        }
    )
    settings = settings.model_copy(update={"correction": edit_settings().correction})
    stages.settings = settings
    stages.reference_max_pixels = 64
    corrector = StubCorrector()
    envelope = EditSourceEnvelope(
        route_id="primary",
        edit_source_orientation="preserve_bytes",
        geometry=SourceGeometryBounds(min_side=4, max_side=64, max_pixels=64**2, size_multiple=4),
        max_aspect_error=0.02,
        reference_family="flux2",
        reference_settings=settings.reference_send.model_copy(
            update={
                "reference_long_side": 8,
                "max_pixels": 64,
                "size_multiple": 4,
                "size_policy": "per_reference",
            }
        ),
        max_reference_images=2,
        max_total_reference_pixels=128,
    )
    service, _, _ = dated(
        tmp_path, settings, stages, corrector=corrector, edit_source_envelope=envelope
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(PAIR, input_image=image(INPUT), n=1),
            (INPUT,),
        )
        assert stages.calls.get("generate_args") is None
        assert len(corrector.calls) == 1, job.record.get("failure")
        refs = stages.calls["accept_args"][0]["references"]
        assert [item.image.descriptor.size.width for item in refs] == [16, 8]
        handoff = corrector.calls[0]
        transport = handoff.edit_reference_plan
        assert transport is not None
        assert transport.source_sha256 == handoff.candidate_sha256
        assert transport.ledger_sha256 == handoff.ledger.sha256
        assert transport.sha256 == job.record["edit_reference_plan_sha256"]
        assert [row.sent_width for row in transport.references] == [8, 8]
        assert transport.references[0].original_sha256 != transport.references[0].sent_sha256
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_input_image_with_user_references_hands_them_to_the_correction_in_order(
    tmp_path: Path,
) -> None:
    # E1c example C1 (decision 497): a reference-guided edit. The references never reach the
    # generator, lead the handoff in request order and keep their digests and bytes.
    settings = edit_settings()
    corrector = StubCorrector()
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    second = png(16, 48, (5, 5, 200))
    job = await finish(
        service,
        GenerationSubmission(
            PROMPT_TAGS,
            input_image=image(INPUT),
            user_references=(image(USER, "red coat"), image(second)),
        ),
        (INPUT, USER, second),
    )
    assert job.state is State.COMPLETED, job.record
    assert stages.calls.get("generate_args") is None
    (handoff,) = corrector.calls
    assert [item.sha256 for item in handoff.user_references] == [sha(USER), sha(second)]
    assert [item.data for item in handoff.user_references] == [USER, second]
    assert [item.subject for item in handoff.user_references] == [
        "red coat",
        "reference provided with the request",
    ]
    assert handoff.candidate_bytes == INPUT
    rows = job.record["user_references"]
    assert [row["sha256"] for row in rows] == [sha(USER), sha(second)]
    assert [row["label_used"] for row in rows] == [True, False]
    assert {row["class"] for row in rows} == {"user_supplied"}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_without_user_references_hands_none_to_the_correction(tmp_path: Path) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert corrector.calls[0].user_references == ()
    assert "user_references" not in job.record
    await service.aclose()


@pytest.mark.asyncio
async def test_an_editor_that_takes_no_references_is_reported_in_the_requests_terms(
    tmp_path: Path,
) -> None:
    # E1c example C3: the correction refused for lack of reference capability; the record names
    # the request-level reason, and the unedited input is not presented as a corrected result.
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo = {"reason_code": "references_unsupported", "passed": False}
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT), user_references=(image(USER),)),
        (INPUT, USER),
    )
    assert job.record["correction"]["status"] == "not_corrected"
    assert job.record["correction"]["reason"] == "user_references_with_input_image_unsupported"
    await service.aclose()


@pytest.mark.asyncio
async def test_the_support_stage_reason_is_kept_for_references_the_editor_was_not_required_to_take(
    tmp_path: Path,
) -> None:
    # A generation-flow job's references are optional: the editor's own refusal (here of the
    # knowledge-base references) is not renamed as if the user's references had been refused.
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo = {"reason_code": "references_unsupported", "passed": False}
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, user_references=(image(USER),)), (USER,)
    )
    assert job.record["correction"]["reason"] == "references_unsupported"
    await service.aclose()


@pytest.mark.asyncio
async def test_the_support_stage_reason_is_kept_when_the_job_has_no_user_references(
    tmp_path: Path,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo = {"reason_code": "references_unsupported", "passed": False}
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert job.record["correction"]["reason"] == "references_unsupported"
    await service.aclose()


@pytest.mark.asyncio
async def test_an_undecodable_user_reference_fails_the_edit_job_by_name(tmp_path: Path) -> None:
    broken = b"\x89PNG\r\n\x1a\nnot-a-png"
    settings = edit_settings()
    corrector = StubCorrector()
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service,
        GenerationSubmission(
            PROMPT_TAGS, input_image=image(INPUT), user_references=(image(broken),)
        ),
        (INPUT, broken),
    )
    assert job.state is State.FAILED and corrector.calls == []
    assert stages.calls.get("generate_args") is None
    assert "user_references_invalid" in str(job.record.get("failure"))
    await service.aclose()


def test_a_reference_the_correction_stage_cannot_take_refuses_the_job() -> None:
    from image_correction.generation_pipeline import GenerationPipelineService, StageFailureError

    broken = b"\x89PNG\r\n\x1a\nnot-a-png"
    service = SimpleNamespace(
        _settings=SimpleNamespace(reference_send=SimpleNamespace(max_decode_pixels=1_000_000))
    )
    run = SimpleNamespace(
        submission=SimpleNamespace(input_image=None, user_references=(image(broken),)),
        request_images=(broken,),
    )
    with pytest.raises(StageFailureError) as refused:
        GenerationPipelineService._correction_user_references(
            service,  # type: ignore[arg-type]
            run,
        )
    assert refused.value.code == "user_reference_unusable"


@pytest.mark.asyncio
async def test_a_generation_flow_job_hands_its_user_references_to_the_correction_as_optional(
    tmp_path: Path,
) -> None:
    # E1c, decision 497 (bound to the whole job): the references that conditioned the generator
    # also go to the correction edit; unlike the edit flow's they may be left out by an editor
    # that cannot take them, with a recorded reason.
    settings = edit_settings()
    corrector = StubCorrector()
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, user_references=(image(USER, "mine"),)),
        (USER,),
    )
    assert job.state is State.COMPLETED, job.record
    assert stages.calls.get("generate_args") is not None
    (handoff,) = corrector.calls
    assert [(item.sha256, item.data, item.subject) for item in handoff.user_references] == [
        (sha(USER), USER, "mine")
    ]
    assert [item.required for item in handoff.user_references] == [False]
    assert "user_references_not_sent" not in job.record["correction"]
    await service.aclose()


@pytest.mark.asyncio
async def test_an_edit_flow_job_requires_its_user_references_of_the_editor(
    tmp_path: Path,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT), user_references=(image(USER),)),
        (INPUT, USER),
    )
    assert [item.required for item in corrector.calls[0].user_references] == [True]
    await service.aclose()


@pytest.mark.asyncio
async def test_the_record_names_why_the_editor_was_not_sent_the_user_references(
    tmp_path: Path,
) -> None:
    # The correction still ran and passed; the reason sits beside the verdict, never in place of
    # it, and a job whose editor took the references has no such key.
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo = {"user_references_not_sent": "editor_takes_no_references"}
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, user_references=(image(USER),)),
        (USER,),
    )
    part = job.record["correction"]
    assert part["user_references_not_sent"] == "editor_takes_no_references"
    assert part["status"] == "corrected"
    await service.aclose()


@pytest.mark.asyncio
async def test_the_edit_source_long_side_resizes_the_candidate_and_keeps_the_ratio(
    tmp_path: Path,
) -> None:
    settings = edit_settings(request_images=request_settings(edit_source_long_side=24))
    corrector = StubCorrector()
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert decoded_size(corrector.calls[0].candidate_bytes) == (24, 12)
    document = job.record["edit_source"]
    assert sha(INPUT) in str(document) and corrector.calls[0].candidate_sha256 in str(document)
    await service.aclose()


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\x89PNG\r\n\x1a\nnot-a-png", "input_image_invalid"),
        # Alpha is kept while the bytes stay as they are; a resize would flatten it (refused).
        (rgba_png(), "edit_source_alpha_unsupported"),
    ],
    ids=["undecodable", "alpha-resized"],
)
@pytest.mark.asyncio
async def test_an_unusable_edit_source_fails_the_job_by_name(
    tmp_path: Path, data: bytes, code: str
) -> None:
    settings = edit_settings(request_images=request_settings(edit_source_long_side=4))
    corrector = StubCorrector()
    service, stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(service, GenerationSubmission(PROMPT_TAGS, input_image=image(data)), (data,))
    assert job.state is State.FAILED and corrector.calls == []
    assert stages.calls.get("generate_args") is None
    assert code in str(job.record.get("failure"))
    await service.aclose()


# --- reference as canvas (decision 352) -------------------------------------------------------


def strength_of(role: ReferenceRole) -> BindingStrength:
    """A placement guide may only guide; the other roles of these tests must match."""

    if role is ReferenceRole.PLACEMENT_GUIDE:
        return BindingStrength.SHOULD_GUIDE
    return BindingStrength.MUST_MATCH


def canvas_setup(role: ReferenceRole = ReferenceRole.PLACEMENT_GUIDE, **changes: Any):
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    refs = {
        cat: [Ref("cat-1", raw=0.9, role=role, strength=strength_of(role), width=40, height=20)],
        hat: [Ref("hat-1", raw=0.85, width=8, height=8)],
    }
    settings, stages, kb = retrieval_setup(refs)
    stages.reference_family = "qwen_image"
    full = settings.model_copy(
        update={
            "correction": corrected(correct_when="always").correction,
            "request_images": request_settings(
                reference_as_canvas="on", canvas_roles=(ReferenceRole.PLACEMENT_GUIDE,), **changes
            ),
        }
    )
    stages.settings = full
    return full, stages, kb


@pytest.mark.asyncio
async def test_a_canvas_role_reference_is_the_edit_source_and_labelled(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup()
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert stages.calls.get("generate_args") is None
    assert job.record["canvas"]["status"] == "used"
    assert job.record["generation"]["source"] == "reference_canvas"
    assert "reference_used_as_canvas" in job.record["labels"]
    assert corrector.calls[0].candidate_sha256 == job.record["canvas"]["source_sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_canvas_without_the_frozen_cloud_grant_is_not_eligible_under_allow_cloud(
    tmp_path: Path,
) -> None:
    # Review 1 F1: the canvas is the candidate a cloud editor or verifier would receive, so with
    # `allow_cloud` it needs the same grant as a reference; denied -> generate as usual.
    settings, stages, _kb = canvas_setup()
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    submission = GenerationSubmission(service._stages.plan_text, n=1, allow_cloud=True)
    job = await finish(service, submission)
    assert job.record["canvas"] == {
        "status": "not_eligible",
        "reason": "canvas_cloud_cloud_rights_unproven",
    }
    assert "reference_used_as_canvas" not in job.record.get("labels", [])
    assert stages.calls["generate_args"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_canvas_with_the_frozen_cloud_grant_is_used_under_allow_cloud(
    tmp_path: Path,
) -> None:
    settings, stages, _kb = canvas_setup()
    stages.canvas_cloud_reason = None
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finish(
        service, GenerationSubmission(service._stages.plan_text, n=1, allow_cloud=True)
    )
    assert job.record["canvas"]["status"] == "used"
    assert stages.calls["canvas_cloud_withhold_reason"]
    assert stages.calls.get("generate_args") is None
    assert corrector.calls[0].candidate_sha256 == job.record["canvas"]["source_sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_canvas_for_a_local_job_never_asks_for_a_cloud_grant(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup()
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(
        service, GenerationSubmission(service._stages.plan_text, n=1, allow_cloud=False)
    )
    assert job.record["canvas"]["status"] == "used"
    assert "canvas_cloud_withhold_reason" not in stages.calls
    await service.aclose()


@pytest.mark.asyncio
async def test_the_canvas_takes_the_edit_source_long_side(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup(edit_source_long_side=20)
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert job.record["canvas"]["status"] == "used"
    assert decoded_size(corrector.calls[0].candidate_bytes) == (20, 10)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_reference_outside_the_canvas_roles_is_never_the_canvas(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup(role=ReferenceRole.COMPONENT_EVIDENCE)
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert "canvas" not in job.record and "labels" not in job.record
    assert stages.calls["generate_args"]
    await service.aclose()


@pytest.mark.asyncio
async def test_the_canvas_is_not_eligible_beside_user_references(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup()
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector())
    job = await finish(
        service,
        GenerationSubmission(service._stages.plan_text, n=1, user_references=(image(USER),)),
        (USER,),
    )
    assert job.record["canvas"] == {"status": "not_eligible", "reason": "user_references_present"}
    assert stages.calls["generate_args"] and "labels" not in job.record
    await service.aclose()


@pytest.mark.asyncio
async def test_the_canvas_is_not_eligible_under_the_resume_policy(tmp_path: Path) -> None:
    settings, stages, _kb = canvas_setup()
    store = build_store(tmp_path, interruption_policy="resume")
    service, _, _ = dated(tmp_path, settings, stages, corrector=StubCorrector(), store=store)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert job.record["canvas"] == {"status": "not_eligible", "reason": "resume_policy"}
    assert stages.calls["generate_args"]
    await service.aclose()


# --- the place label (decision 351) -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_place_judged_only_against_a_place_reference_is_labelled(tmp_path: Path) -> None:
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    refs = {
        cat: [
            Ref(
                "cat-1",
                raw=0.9,
                role=ReferenceRole.PLACEMENT_GUIDE,
                strength=BindingStrength.SHOULD_GUIDE,
            )
        ],
        hat: [Ref("hat-1", raw=0.85)],
    }
    settings, stages, _kb = retrieval_setup(refs)
    settings = settings.model_copy(
        update={
            "place_identity": GenerationPlaceIdentitySettings(
                mode="label",
                reference_roles=(ReferenceRole.PLACEMENT_GUIDE,),
            )
        }
    )
    stages.settings = settings
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert job.record["place_identity"]["label"] == "place_identity_unverified"
    assert "place_identity_unverified" in job.record["labels"]
    off = settings.model_copy(update={"place_identity": None})
    stages.settings = off
    second, _, _ = dated(tmp_path / "off", off, stages)
    other = await finish(second, GenerationSubmission(second._stages.plan_text, n=1))
    assert "place_identity" not in other.record and "labels" not in other.record
    await service.aclose()
    await second.aclose()


# --- variant selection (decision 357) -----------------------------------------------------------


def variant_setup(tags: dict[str, str | None], tie_rule: str, mode: str = "on"):
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    cats = [
        Ref(record_id, raw=0.9 - 0.01 * index, variant_tag=tags[record_id])
        for index, record_id in enumerate(tags)
    ]
    settings, stages, kb = retrieval_setup({cat: cats, hat: [Ref("hat-1", raw=0.85)]})
    settings = settings.model_copy(
        update={
            "variant_selection": GenerationVariantSelectionSettings(mode=mode, tie_rule=tie_rule)
        }
    )
    stages.settings = settings
    stages.reference_family = "qwen_image"
    stages.variant_readings = {cat: VariantReading("cat", "unspecified", None, ())}
    return settings, stages, kb


def sent_ids(job: Any) -> list[str]:
    return [item["reference_asset_id"] for item in job.record["reference_send"]["sent"]]


@pytest.mark.parametrize(
    ("tags", "tie_rule", "kept", "capped", "decided"),
    [
        ({"cat-1": "red", "cat-2": "blue"}, "highest_ranked", {"cat-1", "hat-1"}, False, True),
        ({"cat-1": "red", "cat-2": "blue"}, "drop_keyword", {"hat-1"}, True, True),
        (
            {"cat-1": "red", "cat-2": "blue", "cat-3": "blue"},
            "drop_keyword",
            {"cat-2", "cat-3", "hat-1"},
            False,
            True,
        ),
        (
            {"cat-1": None, "cat-2": "blue"},
            "drop_keyword",
            {"cat-1", "cat-2", "hat-1"},
            False,
            True,
        ),
    ],
    ids=["tie-highest", "tie-dropped", "most-references", "untagged-kept"],
)
@pytest.mark.asyncio
async def test_variant_selection_sends_one_variant_or_names_the_ambiguity(
    tmp_path: Path,
    tags: dict[str, str | None],
    tie_rule: str,
    kept: set[str],
    capped: bool,
    decided: bool,
) -> None:
    settings, stages, _kb = variant_setup(tags, tie_rule)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert job.state is not State.FAILED, job.record
    assert set(sent_ids(job)) == {f"asset-{name}" for name in kept}
    assert ("variant_ambiguous" in job.record["caps"]) is capped
    assert bool(job.record["retrieval"].get("variants")) is decided
    await service.aclose()


def dropped_outcomes(job: Any) -> dict[str, str]:
    trim = job.record["retrieval"]["reference_trim"]
    return {item["reference_asset_id"]: item["outcome"] for item in trim["dropped"]}


@pytest.mark.parametrize(
    ("tags", "reading", "reason", "outcome", "capped"),
    [
        ({"cat-1": "cat", "cat-2": "blue"}, None, "model_reading_unavailable", "ambiguous", True),
        (
            {"cat-1": "cat", "cat-2": "blue"},
            VariantReading("cat", "selected", "cat", ()),
            "named",
            "not_selected",
            False,
        ),
        ({"cat-1": "red", "cat-2": "blue"}, None, "model_reading_unavailable", "ambiguous", True),
    ],
    ids=["unproven-touched", "proven-empty", "unproven-untouched"],
)
@pytest.mark.asyncio
async def test_a_missing_model_variant_field_drops_every_variant_with_the_ambiguous_label(
    tmp_path: Path,
    tags: dict[str, str | None],
    reading: VariantReading | None,
    reason: str,
    outcome: str,
    capped: bool,
) -> None:
    settings, stages, _kb = variant_setup(tags, "highest_ranked")
    stages.variant_readings = (
        {} if reading is None else {next(iter(stages.variant_readings)): reading}
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert job.state is not State.FAILED, job.record
    (decision,) = job.record["retrieval"]["variants"].values()
    assert decision["reason"] == reason
    dropped = dropped_outcomes(job)
    cats = {name: dropped.get(f"asset-{name}") for name in tags}
    if outcome == "ambiguous":
        assert set(cats.values()) == {"dropped_variant_ambiguous"}
        assert not {item for item in sent_ids(job) if item.startswith("asset-cat")}
    else:
        assert "dropped_variant_ambiguous" not in cats.values()
        assert "dropped_variant_not_selected" in cats.values()
    assert ("variant_ambiguous" in job.record["caps"]) is capped
    await service.aclose()


@pytest.mark.asyncio
async def test_variant_selection_off_keeps_the_rank_order_and_adds_no_record(
    tmp_path: Path,
) -> None:
    settings, stages, _kb = variant_setup({"cat-1": "red", "cat-2": "blue"}, "drop_keyword", "off")
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    assert "variants" not in job.record["retrieval"]
    assert "variant_ambiguous" not in job.record["caps"]
    await service.aclose()
