"""Uploaded and generated sources on the hosted OpenAI editor route: envelope and origin.

The planner, the acceptance stage and the corrector are labelled doubles. The profile, the source
envelope, the generation pipeline and the request builder are the real ones. No live evidence.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from generation_leg_rig import JOB, LegRig
from path_b_rig import SOURCE as LEG_SOURCE

from image_correction import planning_dispatch as pd
from image_correction.generation_correction import GenerationCorrectionError
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission
from image_correction.generation_pipeline_runtime import _edit_source_envelope
from image_correction.generation_reference_send import CAP_REFERENCE_SEND_DROPPED
from image_correction.generation_request_images import EditSourceEnvelope, RequestImageError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_gemini_generator import committed
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    PAIR,
    PROMPT_TAGS,
    USER,
    canvas_setup,
    dated,
    edit_settings,
    finish,
    image,
    request_settings,
    retrieval_setup,
    sha,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_direct_edit_receivers import ReceiverProbeStages
from tests.unit.test_generation_retrieval import _keyword_set
from tests.unit.test_openai_image_backend import key_double  # noqa: F401
from tests.unit.test_openai_image_correction_route import (
    ROUTE,
    SOFT,
    WHOLE,
    payload,
    record,
    resolve,
)

pytestmark = pytest.mark.usefixtures("no_network")


# INPUT is 48 x 24 and USER is 64 x 32.
def own_size() -> dict[str, Any]:
    return {"edit_canvas": "source"}


def hosted(root: Path, transport: str = SOFT, **changes: Any) -> Any:
    raw = payload(root, transport, **changes)
    raw["generation_pipeline"] = copy.deepcopy(committed("dev")["generation_pipeline"])
    # A generation job may not permit more than the correction service of this profile.
    raw["generation_pipeline"]["correction"]["permissions"]["partial_result"] = False
    return resolve(root, raw)


def wired(root: Path, transport: str = SOFT, **changes: Any) -> EditSourceEnvelope:
    envelope = _edit_source_envelope(hosted(root, transport, **changes))
    assert envelope is not None
    return envelope


async def edited(
    root: Path, envelope: EditSourceEnvelope | None, *references: bytes, **settings_changes: Any
) -> tuple[Any, ReceiverProbeStages, StubCorrector]:
    settings = edit_settings(**settings_changes)
    stages, corrector = ReceiverProbeStages(settings), StubCorrector()
    service, _, _ = make_service(
        root,
        stages,
        settings=settings,
        corrector=corrector,
        edit_source_envelope=envelope,
        require_edit_source_envelope=True,
    )
    submission = GenerationSubmission(
        PROMPT_TAGS,
        n=1,
        input_image=image(INPUT),
        user_references=tuple(map(image, references)) or None,
    )
    try:
        return await finish(service, submission, (INPUT, *references)), stages, corrector
    finally:
        await service.aclose()


# The source envelope


@pytest.mark.asyncio
@pytest.mark.parametrize("changes", [own_size(), {"size": "48x24"}], ids=["source", "configured"])
@pytest.mark.parametrize("transport", [SOFT, WHOLE])
async def test_hosted_editor_wiring_admits_the_uploaded_source(
    project_tmp: Path, tmp_path: Path, transport: str, changes: dict[str, Any]
) -> None:
    job, stages, corrector = await edited(tmp_path, wired(project_tmp, transport, **changes))
    assert job.state is GenerationJobState.COMPLETED, job.record
    assert "plan" in stages.names() and stages.generator_queries == []
    (handoff,) = corrector.calls
    # The bytes stay the user's own, and the handoff never calls them generated.
    assert handoff.candidate_bytes == INPUT and handoff.source_generated is False
    assert job.record["edit_source"]["editor_route_id"] == ROUTE
    assert job.record["edit_source"]["transform"] == "none"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {},  # The canvas is exactly 8x8.
        {"size": "24x48"},
        own_size() | {"admitted_models__0__limits__edge_multiple": 16, "size": "16x16"},
        own_size() | {"admitted_models__0__limits__min_pixels": 48 * 24 + 1, "size": "64x64"},
        own_size() | {"max_output_pixels": 48 * 24 - 1},
        own_size() | {"max_input_pixels": 48 * 24 - 1},
        own_size() | {"max_input_image_bytes": len(INPUT) - 1},
    ],
    ids=["exact", "turned", "grid", "least-area", "output-area", "input-area", "bytes"],
)
async def test_a_source_the_hosted_editor_cannot_take_is_refused_before_planning(
    project_tmp: Path, tmp_path: Path, changes: dict[str, Any]
) -> None:
    job, stages, corrector = await edited(tmp_path, wired(project_tmp, **changes))
    assert job.state is GenerationJobState.FAILED
    assert job.record["failure"] in {"edit_source_not_fittable", "edit_source_too_large"}
    assert "plan" not in stages.names() and corrector.calls == []


def test_the_hosted_envelope_follows_the_profile(project_tmp: Path) -> None:
    first = wired(project_tmp, **own_size())
    resolved = hosted(
        project_tmp,
        **own_size(),
        max_input_image_bytes=2_000_000,
        max_request_bytes=9_000_001,
        max_input_pixels=500_000,
        max_output_pixels=600_000,
    )
    second = _edit_source_envelope(resolved)
    assert second is not None and second.reference_settings is not None
    correction = resolved.settings.correction
    assert second.route_id == ROUTE and second.geometry.size_multiple == 8
    assert (second.geometry.max_pixels, second.reference_settings.max_pixels) == (500_000, 500_000)
    assert second.editor_max_input_image_bytes == 2_000_000
    assert second.editor_max_total_input_bytes == 6_750_000
    assert second.host_max_image_bytes == correction.service.max_image_bytes
    assert first.geometry.max_pixels > second.geometry.max_pixels
    assert second.max_aspect_error == (
        resolved.settings.generation_pipeline.reference_send.max_aspect_error
    )
    assert not second.automatic_references and second.reference_settings.size_multiple == 1


def test_no_envelope_without_a_runnable_hosted_route(project_tmp: Path) -> None:
    resolved = hosted(project_tmp)
    settings = resolved.settings.model_copy(update={"openai_image": None})
    double: Any = SimpleNamespace(settings=settings, project_paths=resolved.project_paths)
    assert _edit_source_envelope(double) is None
    # The live record shows no whole-image edit.
    evidence = {"mode": "qualified", "qualification_evidence": record(project_tmp)}
    assert _edit_source_envelope(hosted(project_tmp, WHOLE, **evidence)) is None


def test_a_chosen_long_side_lands_on_an_admitted_size(project_tmp: Path) -> None:
    least = {"admitted_models__0__limits__min_pixels": 1000, "size": "40x40"}
    envelope = wired(project_tmp, **own_size(), **least)
    size = envelope.fit(100, 50, 96, 1_000_000)
    assert size == (96, 48) and envelope.admits(*size)
    with pytest.raises(RequestImageError, match="edit_source_not_fittable"):
        envelope.fit(100, 50, 40, 1_000_000)


@pytest.mark.asyncio
async def test_a_source_is_resized_only_by_the_users_own_setting(
    project_tmp: Path, tmp_path: Path
) -> None:
    job, _, corrector = await edited(
        tmp_path,
        wired(project_tmp, **own_size()),
        request_images=request_settings(edit_source_long_side=64),
    )
    assert job.state is GenerationJobState.COMPLETED, job.record
    assert (corrector.calls[0].width, corrector.calls[0].height) == (64, 32)
    assert job.record["edit_source"]["original_sha256"] == sha(INPUT)


# References of an edit


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport", "changes", "failure"),
    [
        (SOFT, {}, None),
        # Decision 1217: the plan keeps the consented bytes and the editor scales them to its cap.
        (SOFT, {"max_input_pixels": 48 * 24}, None),
        (SOFT, {"max_reference_images": 0}, "edit_reference_envelope_exceeded"),
    ],
    ids=["sent-as-uploaded", "over-the-cap", "no-slot"],
)
async def test_a_user_reference_is_sent_as_it_is_or_refused(
    project_tmp: Path,
    tmp_path: Path,
    transport: str,
    changes: dict[str, Any],
    failure: str | None,
) -> None:
    envelope = wired(project_tmp, transport, **own_size(), **changes)
    job, _, corrector = await edited(tmp_path, envelope, USER)
    if failure is not None:
        assert job.state is GenerationJobState.FAILED and job.record["failure"] == failure
        assert corrector.calls == []
        return
    assert job.state is GenerationJobState.COMPLETED, job.record
    plan = corrector.calls[0].edit_reference_plan
    assert plan is not None
    # A grant names the exact bytes, so nothing else may be sent.
    assert [item.sent_sha256 for item in plan.references] == [sha(USER)]
    assert job.record["edit_reference_send"]["transport_stage"] == "authorized_editor"


@pytest.mark.asyncio
async def test_a_user_reference_over_the_correction_host_bound_is_refused(
    project_tmp: Path, tmp_path: Path
) -> None:
    """Scaling at the editor does not lift the decode bound of the correction host."""
    envelope = replace(wired(project_tmp, **own_size()), host_max_image_pixels=48 * 24)
    job, _, corrector = await edited(tmp_path, envelope, USER)
    assert job.state is GenerationJobState.FAILED
    assert job.record["failure"] == "user_references_invalid"
    assert corrector.calls == []


@pytest.mark.asyncio
async def test_store_references_never_reach_the_hosted_editor(
    project_tmp: Path, tmp_path: Path
) -> None:
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    settings, stages, _ = retrieval_setup(
        {cat: [Ref("cat", raw=0.9, width=16, height=8)], hat: [Ref("hat", raw=0.85)]}
    )
    settings = settings.model_copy(update={"correction": edit_settings().correction})
    stages.settings = settings
    corrector = StubCorrector()
    service, _, _ = dated(
        tmp_path,
        settings,
        stages,
        corrector=corrector,
        edit_source_envelope=wired(project_tmp, **own_size()),
    )
    try:
        job = await finish(
            service, GenerationSubmission(PAIR, n=1, input_image=image(INPUT)), (INPUT,)
        )
    finally:
        await service.aclose()
    assert CAP_REFERENCE_SEND_DROPPED in job.record["caps"], job.record
    (handoff,) = corrector.calls
    assert handoff.edit_reference_plan is not None
    assert handoff.edit_reference_plan.references == ()
    assert handoff.edit_reference_plan.bundle_sha256 is None


# The origin of a source


@pytest.mark.asyncio
async def test_only_a_generator_made_candidate_is_handed_over_as_generated(tmp_path: Path) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _, _ = make_service(tmp_path / "made", settings=settings, corrector=corrector)
    await finish(service, GenerationSubmission(PROMPT_TAGS, n=1))
    await service.aclose()
    # A reference adopted as the canvas is nobody's generated picture.
    canvas_settings, stages, _ = canvas_setup()
    service, _, _ = dated(tmp_path / "canvas", canvas_settings, stages, corrector=corrector)
    job = await finish(service, GenerationSubmission(service._stages.plan_text, n=1))
    await service.aclose()
    assert job.record["generation"]["source"] == "reference_canvas"
    assert [item.source_generated for item in corrector.calls] == [True, False]


@pytest.mark.asyncio
async def test_the_corrector_binds_the_origin_into_the_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    plain = {
        "ledger": rig.ledger.model_copy(update={"edit_job": None}),
        "edit_instruction": False,
        "user_references": (),
    }
    digests = set()
    for made in (True, False):
        envelope, _ = rig.corrector._build(rig.handoff(**plain, source_generated=made), JOB)
        request = envelope.request
        assert pd.is_generated_candidate(JOB, request.upstream_metadata) is made
        assert (pd.GENERATION_SOURCE_ORIGIN_KEY in request.upstream_metadata) is made
        digests.add(request.model_dump_json())
    assert len(digests) == 2
    with pytest.raises(GenerationCorrectionError, match="source_origin_binding_mismatch"):
        rig.corrector._build(rig.handoff(source_generated=True), JOB)
    with pytest.raises(TypeError, match="source origin"):
        rig.handoff(**plain, source_generated="yes")
    await rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["generator_output", "uploaded", None])
async def test_a_caller_never_declares_its_source_generated(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, value: Any
) -> None:
    rig = LegRig(project_tmp, monkeypatch)
    envelope, prior = rig.corrector._build(rig.handoff(), JOB)
    request = envelope.request
    metadata = {
        key: item
        for key, item in request.upstream_metadata.items()
        if key != pd.GENERATION_EDIT_SCOPE_KEY and not key.startswith("edit_reference")
    } | {pd.GENERATION_SOURCE_ORIGIN_KEY: value}
    forged = envelope.model_copy(
        update={
            "request": request.model_copy(
                update={"request_id": "caller-job", "upstream_metadata": metadata}
            )
        }
    )
    with pytest.raises(ValueError, match="generated source is declared by in-process"):
        await rig.dispatcher.submit(forged, LEG_SOURCE, "actor-1", edit_entry=True)
    # An in-process typed edit has a supplied source too.
    marked = request.model_copy(
        update={
            "upstream_metadata": request.upstream_metadata
            | {pd.GENERATION_SOURCE_ORIGIN_KEY: value}
        }
    )
    with pytest.raises(ValueError, match="source origin is not admissible"):
        await rig.dispatcher.submit_in_process(
            envelope.model_copy(update={"request": marked}), LEG_SOURCE, "actor-1", prior=prior
        )
    assert rig.store.get_job(JOB) is None and rig.editor.calls == []
    await rig.close()
