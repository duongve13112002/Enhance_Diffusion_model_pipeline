"""Decision 1211, generation side: the request's own restore choice and what the job reports.

The full-chain test joins the real generation service and HTTP route to the real correction side
of ``generation_leg_rig``. Labelled doubles: the scripted generation stages, the stub corrector
and the editor's HTTP adapter. No network, model or provider call is made.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from generation_leg_rig import FROM_GENERATION, IMPLIED, LegRig
from path_b_rig import SOURCE
from pydantic import ValidationError

from image_correction.correction_jobs_api import applied_restoration
from image_correction.generation_http_client import _encode_submission
from image_correction.generation_jobs_api import GenerationJobRequest
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PlanlessEditOptions,
    RequestMask,
)
from image_correction.generation_resume import (
    REQUEST_UNAVAILABLE,
    ResumeRefusedError,
    parse_request,
    request_document,
)
from image_correction.keep_unchanged import RESTORE_OFF_REFUSED, RESTORE_OVERRIDE_REFUSED
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    edit_settings,
    finish,
    image,
    request_settings,
    self_hosted,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_edit_scope import untrusted
from tests.unit.test_generation_jobs_api import ACTOR, CONTRACT, build_app, client_for
from tests.unit.test_generation_request_images import declare, metadata, send
from tests.unit.test_generation_resume_documents import JOB, SUBMISSION

EDIT = GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "with_image", "refused", "status", "code"),
    [
        (True, False, False, 400, "keep_unchanged_requires_input_image"),
        (True, True, True, 422, RESTORE_OVERRIDE_REFUSED),
        (False, True, True, 422, RESTORE_OVERRIDE_REFUSED),
        ("on", True, False, 422, None),
        (1, True, False, 422, None),
        # Null is not "no choice": the caller omits the key for that.
        (None, True, False, 422, None),
        (None, False, False, 422, None),
    ],
)
async def test_a_choice_the_service_cannot_honour_makes_no_job(
    project_tmp: Path,
    value: object,
    with_image: bool,
    refused: bool,
    status: int,
    code: str | None,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, script, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=corrector,
        restore_override_refused=refused,
    )
    fields: dict[str, Any] = {"keep_unchanged": value}
    parts = []
    if with_image:
        fields["input_image"] = declare(INPUT)
        parts = [("input_image", "image/png", INPUT)]
    async with client_for(build_app(service)) as caller:
        response = await send(caller, [metadata(fields), *parts])
    assert response.status_code == status, response.json()
    if code is not None:
        assert code in response.text
    assert script.calls == {} and corrector.calls == []
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("composites", [True, False])
@pytest.mark.parametrize("whole_picture_granted", [True, False])
@pytest.mark.parametrize("mask", [None, RequestMask("a" * 64, "image/png")])
@pytest.mark.parametrize("choice", [None, True, False])
async def test_off_is_refused_before_any_stage_where_the_edit_is_surely_composited(
    project_tmp: Path,
    choice: bool | None,
    mask: RequestMask | None,
    whole_picture_granted: bool,
    composites: bool,
) -> None:
    settings = edit_settings(request_images=request_settings())
    assert settings.correction is not None
    permissions = settings.correction.permissions.model_copy(
        update={"global_edit": whole_picture_granted}
    )
    settings = settings.model_copy(
        update={"correction": settings.correction.model_copy(update={"permissions": permissions})}
    )
    service, script, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=StubCorrector(),
        composites_every_local_edit=composites,
        user_mask_pixel_change_threshold=0,
    )
    submission = replace(EDIT, keep_unchanged=choice, user_mask=mask)
    if composites and choice is False and (mask is not None or not whole_picture_granted):
        with pytest.raises(GenerationPipelineError) as caught:
            service._resolve(submission)
        assert (caught.value.code, caught.value.status) == (RESTORE_OFF_REFUSED, 422)
    else:
        assert service._resolve(submission).requested.keep_unchanged is choice
    assert script.calls == {}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_refusing_profile_still_takes_a_request_without_a_choice(project_tmp: Path) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=corrector,
        restore_override_refused=True,
    )
    await finish(service, EDIT, (INPUT,))
    assert corrector.calls[0].keep_unchanged is None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_service_without_a_correction_stage_refuses_the_field(project_tmp: Path) -> None:
    service, script, _ = make_service(project_tmp)
    assert "keep_unchanged" in service.unsupported_request_fields
    with pytest.raises(GenerationPipelineError, match="keep_unchanged_unsupported"):
        await finish(service, GenerationSubmission(PROMPT_TAGS, keep_unchanged=True))
    assert script.calls == {}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_pipeline_caller_cannot_pass_a_value_that_is_no_boolean(project_tmp: Path) -> None:
    settings = edit_settings()
    service, _, _ = make_service(
        project_tmp, self_hosted(settings), settings=settings, corrector=StubCorrector()
    )
    for value in (1, 0, "off", {"enabled": True}):
        with pytest.raises(GenerationPipelineError, match="keep_unchanged_invalid"):
            request = replace(EDIT, keep_unchanged=value)  # type: ignore[arg-type]
            await finish(service, request, (INPUT,))
    await service.aclose()


@pytest.mark.parametrize("choice", [True, False])
def test_the_client_sends_the_choice_the_route_reads_and_nothing_when_unset(choice: bool) -> None:
    assert "keep_unchanged" not in json.loads(_encode_submission(EDIT))
    stated = _encode_submission(replace(EDIT, keep_unchanged=choice))
    assert GenerationJobRequest.model_validate_json(stated).submission().keep_unchanged is choice
    with pytest.raises(ValidationError):
        GenerationJobRequest.model_validate(
            {"schema_version": CONTRACT, "prompt": "p", "keep_unchanged": "true"}
        )


def test_the_choice_is_part_of_the_request_digest_only_when_given(project_tmp: Path) -> None:
    settings = edit_settings()
    service, _, _ = make_service(
        project_tmp, self_hosted(settings), settings=settings, corrector=StubCorrector()
    )
    absent, on, off = (
        service._resolve(replace(EDIT, keep_unchanged=choice)) for choice in (None, True, False)
    )
    assert "keep_unchanged" not in json.dumps([absent.document(), absent.record_document()])
    for resolved, choice in ((on, True), (off, False)):
        assert resolved.document()["requested"]["keep_unchanged"] is choice
        assert resolved.record_document()["keep_unchanged"] is choice
    assert len({absent.sha256(), on.sha256(), off.sha256()}) == 3


def test_a_stored_request_with_a_choice_can_be_resumed() -> None:
    for choice in (True, False):
        requested = {**SUBMISSION["requested"], "keep_unchanged": choice}
        stated = {**SUBMISSION, "requested": requested}
        assert parse_request(request_document(JOB, stated)) == stated
    for broken in (
        {**SUBMISSION, "requested": {**SUBMISSION["requested"], "keep_unchanged": 1}},
        # The profile decides an absent choice, so no resolved value exists to store.
        {**SUBMISSION, "resolved": {**SUBMISSION["resolved"], "keep_unchanged": True}},
    ):
        with pytest.raises(ResumeRefusedError) as caught:
            parse_request(request_document(JOB, broken))
        assert caught.value.reason == REQUEST_UNAVAILABLE


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", [None, True, False])
async def test_the_job_hands_the_choice_over_and_records_what_was_applied(
    project_tmp: Path, choice: bool | None
) -> None:
    applied = {
        "requested": choice,
        "effective": choice is True,
        "restored_fraction": 0.25 if choice else 0.0,
        "skip_reason": None,
    }
    settings = edit_settings()
    corrector = StubCorrector()
    corrector.echo = {"keep_unchanged": applied}
    service, _, _ = make_service(
        project_tmp, self_hosted(settings), settings=settings, corrector=corrector
    )
    job = await finish(service, replace(EDIT, keep_unchanged=choice), (INPUT,))
    assert corrector.calls[0].keep_unchanged is choice
    assert job.record["correction"]["keep_unchanged"] == applied
    assert job.record["request"].get("keep_unchanged") is choice
    corrector.echo = {}
    job = await finish(service, EDIT, (INPUT,), key="k2")
    assert "keep_unchanged" not in job.record["correction"]
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", [None, True, False])
async def test_an_http_edit_carries_the_choice_to_the_correction_job_and_back(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, choice: bool | None
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION, IMPLIED))
    settings = edit_settings(correction=corrected().correction)
    service, _, _ = make_service(
        project_tmp / "generation",
        untrusted(self_hosted(settings)),
        settings=settings,
        corrector=rig.corrector,
        planless_edit=PlanlessEditOptions(
            from_generation=True, implied_whole_image_scope=True, deliver_edit=True
        ),
    )
    fields = {
        "input_image": declare(SOURCE),
        **({} if choice is None else {"keep_unchanged": choice}),
    }
    async with client_for(build_app(service)) as caller:
        response = await send(caller, [metadata(fields), ("input_image", "image/png", SOURCE)])
    assert response.status_code == 202, response.json()
    await service.wait_idle()
    job = await service.get(ACTOR, response.json()["job_id"])
    correction = job.record["correction"]
    assert len(rig.editor.calls) == 1, correction
    stored = applied_restoration(rig.store, correction["correction_job_id"])
    assert stored is not None and stored["requested"] is choice
    # The rig's profile has the step off, so only an explicit "on" turns it on.
    assert stored["effective"] is (choice is True)
    assert correction["keep_unchanged"] == stored
    await service.aclose()
    await rig.close()
