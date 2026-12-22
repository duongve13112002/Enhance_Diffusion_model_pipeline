"""Decision 1052, generation side: the ``edit_scope`` field, the skip rule and the delivered image.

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
from generation_leg_rig import AFTER_VIOLATION, FROM_GENERATION, IMPLIED, REFERENCES, LegRig
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import SOURCE
from pydantic import ValidationError

from image_correction import generation_pipeline
from image_correction.deliverable_label import (
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    UNPLANNED_DISPATCH_TOKENS,
    DeliverableLabel,
    label_rank,
)
from image_correction.generation_http_client import _encode_submission
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import GenerationJobRequest
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PlanlessEditOptions,
    _offered_preferred,
)
from image_correction.requirement_ledger import CoverageVerdict
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    edit_settings,
    finish,
    image,
    self_hosted,
    sha,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_jobs_api import ACTOR, CONTRACT, build_app, client_for
from tests.unit.test_generation_request_images import declare, metadata, send

WHOLE = {"kind": "whole_image"}
ON = PlanlessEditOptions(from_generation=True)
IMPLIED_ON = PlanlessEditOptions(from_generation=True, implied_whole_image_scope=True)
TOKEN = "planning_dispatch_unplanned_implied"


def not_passed_settings() -> Any:
    """Correct only a candidate that did not pass, as the committed profiles do."""

    return edit_settings(correction=corrected().correction)


CAPPED = "correction_skipped_capped"
NOTHING_VIOLATED = "correction_skipped_nothing_violated"


def untrusted(script: ScriptedStages) -> ScriptedStages:
    """The scripted planner returns the job's own ledger with an untrusted coverage verdict."""

    real = script.plan

    async def plan(context: Any) -> Any:
        planned = await real(context)
        ledger = planned.ledger.model_copy(
            update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW, "edit_job": "edit-v1"}
        )
        return replace(planned, ledger=ledger)

    script.plan = plan  # type: ignore[method-assign]
    return script


# The request field.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("options", "fields", "status", "code"),
    [
        (None, {"edit_scope": WHOLE, "input_image": True}, 400, "edit_scope_unsupported"),
        (ON, {"edit_scope": WHOLE}, 400, "edit_scope_requires_input_image"),
        (ON, {"edit_scope": {"kind": "region"}, "input_image": True}, 422, None),
        (ON, {"edit_scope": {"kind": "implied"}, "input_image": True}, 422, None),
        (ON, {"edit_scope": {**WHOLE, "granted": True}, "input_image": True}, 422, None),
        (ON, {"edit_scope": "whole_image", "input_image": True}, 422, None),
        (ON, {"edit_scope": {}, "input_image": True}, 422, None),
    ],
)
async def test_a_scope_the_service_cannot_honour_makes_no_job(
    project_tmp: Path,
    options: PlanlessEditOptions | None,
    fields: dict[str, Any],
    status: int,
    code: str | None,
) -> None:
    settings = edit_settings()
    service, script, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=StubCorrector(),
        planless_edit=options,
    )
    parts = []
    if fields.pop("input_image", False):
        fields = {**fields, "input_image": declare(INPUT)}
        parts = [("input_image", "image/png", INPUT)]
    async with client_for(build_app(service)) as caller:
        response = await send(caller, [metadata(fields), *parts])
    assert response.status_code == status, response.json()
    if code is not None:
        assert code in response.text
    assert script.calls == {}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_pipeline_caller_cannot_pass_an_unknown_scope(project_tmp: Path) -> None:
    settings = edit_settings()
    service, _, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=StubCorrector(),
        planless_edit=IMPLIED_ON,
    )
    for scope in ("implied", "region", "", {"kind": "whole_image"}):
        submission = GenerationSubmission(
            PROMPT_TAGS,
            input_image=image(INPUT),
            edit_scope=scope,  # type: ignore[arg-type]
        )
        with pytest.raises(GenerationPipelineError, match="edit_scope_invalid"):
            await finish(service, submission, (INPUT,))
    await service.aclose()


def test_the_client_sends_the_scope_the_route_reads_and_nothing_when_unset() -> None:
    plain = GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT))
    scoped = replace(plain, edit_scope="whole_image")
    assert "edit_scope" not in json.loads(_encode_submission(plain))
    decoded = GenerationJobRequest.model_validate_json(_encode_submission(scoped))
    assert decoded.submission().edit_scope == "whole_image"
    with pytest.raises(ValidationError):
        GenerationJobRequest.model_validate(
            {"schema_version": CONTRACT, "prompt": "p", "edit_scope": {"kind": "global_edit"}}
        )


def test_the_scope_is_part_of_the_request_digest_only_when_given(project_tmp: Path) -> None:
    settings = edit_settings()
    service, _, _ = make_service(
        project_tmp,
        self_hosted(settings),
        settings=settings,
        corrector=StubCorrector(),
        planless_edit=ON,
    )
    plain = GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT))
    without, given = (
        service._resolve(plain),
        service._resolve(replace(plain, edit_scope="whole_image")),
    )
    assert "edit_scope" not in json.dumps(without.document())
    assert given.document()["requested"]["edit_scope"] == WHOLE
    assert without.sha256() != given.sha256()


# The skip rule of ``correct_when: not_passed``.


@pytest.mark.asyncio
@pytest.mark.parametrize("skip", [CAPPED, NOTHING_VIOLATED])
@pytest.mark.parametrize(
    ("options", "scope", "starts"),
    [
        (None, None, False),
        (ON, None, False),
        (ON, "whole_image", True),
        (IMPLIED_ON, None, True),
        (PlanlessEditOptions(implied_whole_image_scope=True, deliver_edit=True), None, False),
    ],
)
async def test_an_untrusted_edit_starts_its_correction_only_when_it_may_be_sent(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: PlanlessEditOptions | None,
    scope: str | None,
    starts: bool,
    skip: str,
) -> None:
    if skip == CAPPED:
        # Labelled double: the verdict carries a limit no correction can lift. Without it the
        # scripted verdict has no violated row, which is the other reason to skip.
        monkeypatch.setattr(
            generation_pipeline, "correction_limits", lambda *_: ("ledger_untrusted",)
        )
    settings = not_passed_settings()
    corrector = StubCorrector(state="failed")
    service, _, _ = make_service(
        project_tmp,
        untrusted(self_hosted(settings)),
        settings=settings,
        corrector=corrector,
        planless_edit=options,
    )
    job = await finish(
        service,
        GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT), edit_scope=scope),
        (INPUT,),
    )
    assert "ledger_untrusted" in job.record["caps"]
    assert len(corrector.calls) == int(starts)
    if starts:
        assert corrector.calls[0].edit_scope == scope
    else:
        assert job.record["correction"]["status"] == "skipped"
        assert job.record["correction"]["reason"] == skip
    assert job.record["result"]["passed"] is False
    await service.aclose()


@pytest.mark.asyncio
async def test_the_lifted_skip_covers_no_trusted_edit_and_no_generation(project_tmp: Path) -> None:
    settings = not_passed_settings()
    corrector = StubCorrector()
    service, _, _ = make_service(
        project_tmp / "edit",
        self_hosted(settings),
        settings=settings,
        corrector=corrector,
        planless_edit=IMPLIED_ON,
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert job.record["correction"]["reason"] == "candidate_passed"
    await service.aclose()
    # The same options and an untrusted ledger, but a picture to generate, not an edit.
    service, _, _ = make_service(
        project_tmp / "picture",
        untrusted(self_hosted(settings)),
        settings=settings,
        corrector=corrector,
        planless_edit=IMPLIED_ON,
    )
    job = await finish(service, GenerationSubmission(PROMPT_TAGS))
    assert job.record["correction"]["reason"] == NOTHING_VIOLATED
    assert corrector.calls == []
    await service.aclose()


# The delivered image.


LABELS = (LABEL_PASSED, LABEL_UNVERIFIED, LABEL_NOT_MET)


def labelled(label: str, *codes: str) -> DeliverableLabel:
    unmet = ("req_1",) if label == LABEL_NOT_MET else ()
    return DeliverableLabel(label, codes if label != LABEL_PASSED else (), unmet)


@given(
    own=st.sampled_from(LABELS),
    offered=st.sampled_from(LABELS),
    token=st.sampled_from([None, *sorted(UNPLANNED_DISPATCH_TOKENS)]),
    enabled=st.booleans(),
)
def test_property_the_key_changes_only_a_tie_won_by_a_plan_less_edit(
    own: str, offered: str, token: str | None, enabled: bool
) -> None:
    mine = labelled(own, "why")
    other = labelled(offered, "why", *([] if token is None else [token]))
    today = label_rank(other) > label_rank(mine)
    tie = label_rank(other) == label_rank(mine)
    tokened = token is not None and offered != LABEL_PASSED
    expected = today or (enabled and tie and tokened)
    assert _offered_preferred(mine, other, unplanned_edit=enabled) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("options", "codes", "edit_wins"),
    [
        (replace(IMPLIED_ON, deliver_edit=True), (TOKEN,), True),
        (IMPLIED_ON, (TOKEN,), False),
        (None, (TOKEN,), False),
        # The correction store's own record names no plan-less dispatch.
        (replace(IMPLIED_ON, deliver_edit=True), ("visual_verification_missing",), False),
    ],
)
async def test_an_equally_labelled_edit_is_delivered_only_behind_its_key(
    project_tmp: Path,
    options: PlanlessEditOptions | None,
    codes: tuple[str, ...],
    edit_wins: bool,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector(state="completed_unverified")
    corrector.echo = {
        "result_sha256": None,
        "delivered_sha256": "e" * 64,
        "delivered_label": labelled(LABEL_UNVERIFIED, *codes).record(),
    }
    service, _, _ = make_service(
        project_tmp,
        untrusted(self_hosted(settings)),
        settings=settings,
        corrector=corrector,
        planless_edit=options,
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    delivered = job.record["deliverable"]
    assert delivered["sha256"] == ("e" * 64 if edit_wins else sha(INPUT))
    assert delivered["kind"] == ("correction" if edit_wins else "generation")
    assert delivered.get("selection_reason") == (None if edit_wins else "tie_generation_wins")
    assert delivered["label"] == LABEL_UNVERIFIED
    assert job.record["result"]["passed"] is False
    await service.aclose()


# The full chain.


@pytest.mark.asyncio
@pytest.mark.parametrize("deliver", [True, False])
@pytest.mark.parametrize("scope", [None, "whole_image"])
async def test_an_http_edit_with_two_references_ends_as_its_own_unverified_edit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, deliver: bool, scope: str | None
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION, IMPLIED, AFTER_VIOLATION))
    settings = not_passed_settings()
    service, _, _ = make_service(
        project_tmp / "generation",
        untrusted(self_hosted(settings)),
        settings=settings,
        corrector=rig.corrector,
        planless_edit=replace(IMPLIED_ON, deliver_edit=deliver),
    )
    first, second = (item.data for item in REFERENCES)
    fields = {
        "input_image": declare(SOURCE),
        "user_references": [declare(first, label="coat"), declare(second, label="eyes")],
        **({} if scope is None else {"edit_scope": {"kind": scope}}),
    }
    parts = [
        ("user_reference-1", "image/png", second),
        metadata(fields),
        ("user_reference-0", "image/png", first),
        ("input_image", "image/png", SOURCE),
    ]
    async with client_for(build_app(service)) as caller:
        response = await send(caller, parts)
    assert response.status_code == 202, response.json()
    await service.wait_idle()
    job = await service.get(ACTOR, response.json()["job_id"])

    ((request, _instruction),) = rig.editor.calls
    assert request.source.data == SOURCE
    assert [item.image.data for item in request.references] == [first, second]
    assert [item.subject for item in request.references] == ["coat", "eyes"]
    assert [item.change_instruction for item in request.edits] == [PROMPT_TAGS]
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED, job.record
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    correction = job.record["correction"]
    assert correction["reason"] == (
        TOKEN if scope is None else "planning_dispatch_unplanned_global"
    )
    delivered = job.record["deliverable"]
    edit = correction["delivered"]["sha256"]
    assert edit != sha(SOURCE)
    assert delivered["sha256"] == (edit if deliver else sha(SOURCE))
    assert delivered["label"] == LABEL_UNVERIFIED
    served = await service.deliverable_image(ACTOR, job.job_id)
    assert sha(served.data) == delivered["sha256"]
    await service.aclose()
    await rig.close()


def test_the_options_accept_only_booleans() -> None:
    with pytest.raises(TypeError):
        PlanlessEditOptions(from_generation=1)  # type: ignore[arg-type]
