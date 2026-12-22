"""Decision 1052, fix round 1: the leak check follows the one delivery decision.

Invariant: with ``candidate_leak_check.mode: ocr`` a correction image is delivered only after it was
read and found clean, whatever state the generation verdict left the job in. A leak or a check that
could not run withholds it. Labelled doubles: scripted OCR reader, verifier transport and corrector;
the last test joins the real correction side of ``generation_leg_rig``. No live call is made.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from generation_leg_rig import FROM_GENERATION, IMPLIED, REFERENCES, LegRig
from path_b_rig import HEIGHT, SOURCE, WIDTH

from image_correction.deliverable_label import LABEL_NOT_MET, LABEL_PASSED, LABEL_UNVERIFIED
from image_correction.generation_acceptance import (
    CANDIDATE_LEAK_CHECK_UNAVAILABLE,
    CANDIDATE_REFERENCE_TEXT_LEAK,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationSubmission,
    PlanlessEditOptions,
    RequestImage,
)
from image_correction.ocr_contracts import OcrResponse
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_acceptance_doubles import MISSING, UNCLEAR, ScriptedTransport
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_candidate_leak_check import (
    ScriptedOcrReader,
    _acceptance_settings,
    _ScriptedCorrector,
)
from tests.unit.test_generation_batch_e1_pipeline import ACTOR, edit_settings, finish
from tests.unit.test_generation_edit_scope import labelled, not_passed_settings, untrusted
from tests.unit.test_source_text_leak_wiring import (
    FIRST,
    PROMPT,
    REFERENCE,
    REFERENCE_SHA,
    _RecordingLeakStages,
    boxed,
    caption,
    pixels,
)

pytestmark = pytest.mark.usefixtures("no_network")

State = GenerationJobState
TOKEN = "planning_dispatch_unplanned_implied"
INPUT = pixels(((FIRST, (0, 90, 0)),))
EDITED = pixels(((FIRST, (90, 0, 0)),))
EDITED_SHA = hashlib.sha256(EDITED).hexdigest()
DELIVER = PlanlessEditOptions(
    from_generation=True, implied_whole_image_scope=True, deliver_edit=True
)
KEYS_OFF = PlanlessEditOptions()
VERDICTS: dict[State, dict[str, Any]] = {
    State.NEEDS_REVIEW: {"answers": {"r0": UNCLEAR}},
    State.COMPLETED_UNVERIFIED: {"error": RuntimeError("verifier_down")},
    State.NOT_COMPLETED: {"answers": {"r0": MISSING}},
}
OFFERS = {
    "plan_less": (LABEL_UNVERIFIED, TOKEN),
    "planned": (LABEL_UNVERIFIED, "visual_verification_missing"),
    "plan_less_not_met": (LABEL_NOT_MET, TOKEN),
    "claims_a_pass": (LABEL_PASSED,),
}


def ocr(settings: Any) -> Any:
    return settings.model_copy(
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


def edited_reply(check: str) -> OcrResponse | Exception:
    """What the reader says about the edit: nothing, the reference's caption, or no answer."""

    if check == "unavailable":
        return RuntimeError("reader_down")
    return boxed(((caption(), FIRST),) if check == "leak" else ())


async def run_edit(
    root: Path, state: State, offer: str, options: PlanlessEditOptions, check: str
) -> tuple[Any, ScriptedOcrReader]:
    settings = ocr(edit_settings())
    reader = ScriptedOcrReader(
        "surya",
        {
            hashlib.sha256(INPUT).hexdigest(): boxed(()),
            REFERENCE_SHA: boxed(((caption(), (0, 0, 30, 10)),), size=(32, 16)),
            EDITED_SHA: edited_reply(check),
        },
    )
    stages = _RecordingLeakStages(
        settings, leak_readers=(reader,), transport=ScriptedTransport(**VERDICTS[state])
    )
    stages.reference_family = "qwen_image"
    corrector = _ScriptedCorrector(
        corrected_bytes=EDITED,
        passed=False,
        state="completed_unverified",
        reason_code=TOKEN,
        delivered_label=labelled(*OFFERS[offer]).record(),
    )
    service, _, _ = make_service(
        root, stages, settings=settings, corrector=corrector, planless_edit=options
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PROMPT,
                input_image=RequestImage(hashlib.sha256(INPUT).hexdigest(), "image/png"),
                user_references=(RequestImage(REFERENCE_SHA, "image/png", label="style"),),
            ),
            (INPUT, REFERENCE),
        )
    finally:
        await service.aclose()
    return job, reader


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [DELIVER, KEYS_OFF], ids=["key_on", "keys_off"])
@pytest.mark.parametrize("offer", OFFERS)
@pytest.mark.parametrize("state", VERDICTS, ids=lambda item: item.value)
async def test_every_delivered_correction_image_was_read_and_clean(
    project_tmp: Path, state: State, offer: str, options: PlanlessEditOptions
) -> None:
    wins_by_key = options is DELIVER and offer == "plan_less"
    # A better label wins with no key: an unverified edit of a source measured as not met.
    wins_today = state is State.NOT_COMPLETED and offer != "plan_less_not_met"
    # The not-met tie: the source and the edit are both ``not_met``.
    wins_tie = options is DELIVER and state is State.NOT_COMPLETED and offer == "plan_less_not_met"
    delivered = wins_by_key or wins_today or wins_tie
    for check in ("clean", "leak", "unavailable"):
        job, reader = await run_edit(project_tmp / check, state, offer, options, check)
        record = job.record
        assert record["result"]["passed"] is False and "pass_proof" not in record
        assert reader.calls.count(EDITED_SHA) == int(delivered)
        if not delivered:
            # Nothing of the correction reaches the user, so nothing was read or recorded.
            assert "corrected_candidate_leak" not in record
            assert record["deliverable"]["kind"] == "generation" and job.state is state
            continue
        leak = record["corrected_candidate_leak"]
        assert leak["candidate_sha256"] == EDITED_SHA
        if check == "clean":
            assert leak["status"] == "passed"
            assert record["deliverable"]["kind"] == "correction" and job.state is state
            assert record["deliverable"]["sha256"] == EDITED_SHA
            continue
        assert record["deliverable"]["kind"] == "generation"
        assert record["deliverable"]["sha256"] != EDITED_SHA
        assert record["deliverable"]["correction_result_sha256"] is None
        assert "delivered" not in record["correction"]
        assert record["correction"]["status"] == "not_corrected"
        if check == "leak":
            assert leak["status"] == "leak_detected"
            assert (job.state, job.reason_code) == (
                State.NOT_COMPLETED,
                CANDIDATE_REFERENCE_TEXT_LEAK,
            )
        else:
            # A check that could not run changes no state of a job that had not passed.
            assert leak["status"] == "unavailable"
            assert (job.state, job.reason_code) == (state, CANDIDATE_LEAK_CHECK_UNAVAILABLE)


@pytest.mark.asyncio
@pytest.mark.parametrize("check", ["clean", "leak", "unavailable"])
async def test_the_real_plan_less_edit_is_served_only_when_clean(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    rig = LegRig(project_tmp, monkeypatch, keys=(FROM_GENERATION, IMPLIED))
    settings = ocr(not_passed_settings())
    known = {SOURCE, *(item.data for item in REFERENCES)}
    size = (WIDTH, HEIGHT)

    def read(data: bytes) -> OcrResponse:
        if data == SOURCE:
            return boxed((), size=size)
        if data in known:
            return boxed(((caption(), (0, 0, 30, 10)),), size=size)
        reply = edited_reply(check)
        if isinstance(reply, Exception):
            raise reply
        return boxed(((caption(), FIRST),) if check == "leak" else (), size=size)

    stages = _RecordingLeakStages(settings, leak_readers=(ScriptedOcrReader("surya", read),))
    stages.reference_family = "qwen_image"
    service, _, _ = make_service(
        project_tmp / "generation",
        untrusted(stages),
        settings=settings,
        corrector=rig.corrector,
        planless_edit=replace(DELIVER),
    )
    submission = GenerationSubmission(
        PROMPT,
        input_image=RequestImage(hashlib.sha256(SOURCE).hexdigest(), "image/png"),
        user_references=tuple(
            RequestImage(item.sha256, item.media_type, label=item.subject) for item in REFERENCES
        ),
    )
    job = await finish(service, submission, (SOURCE, *(item.data for item in REFERENCES)))
    assert len(rig.editor.calls) == 1
    served = await service.deliverable_image(ACTOR, job.job_id)
    assert (served.data == SOURCE) is (check != "clean")
    assert job.record["deliverable"]["label"] == LABEL_UNVERIFIED
    status = {"clean": "passed", "leak": "leak_detected"}.get(check, check)
    assert job.record["corrected_candidate_leak"]["status"] == status
    assert job.record["result"]["passed"] is False
    await service.aclose()
    await rig.close()
