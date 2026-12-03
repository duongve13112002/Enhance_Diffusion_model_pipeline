"""Reviewed edit reference rosters through CPU fixtures and labelled doubles."""

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction import reference_dispatch
from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.generation_pipeline import GenerationPipelineService, GenerationSubmission
from image_correction.generation_request_images import EditSourceEnvelope
from image_correction.reference_downscale import cap_request_references
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    PAIR,
    USER,
    StubCorrector,
    _keyword_set,
    dated,
    edit_settings,
    finish,
    image,
    retrieval_setup,
)
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_reference_downscale import _cap, _run, _two_reference_request


@pytest.mark.parametrize(
    ("mode", "failure"),
    [
        ("retrieved_without_reference_support", None),
        ("user_without_reference_support", "edit_reference_envelope_exceeded"),
        ("duplicate_blob", "edit_reference_plan_incomplete"),
        ("withheld", "edit_reference_rights_unproven"),
        ("cloud_resize", "edit_reference_derivative_rights_unproven"),
        ("qwen_over_cap", "edit_mandatory_reference_unusable"),
        ("missing_envelope", "editor_envelope_unproven"),
        ("stale_plan", "edit_reference_plan_mismatch"),
    ],
)
@pytest.mark.asyncio
async def test_edit_source_reference_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, failure: str | None
) -> None:
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    duplicate = mode == "duplicate_blob"
    first = (
        Ref("cat", raw=0.9, width=64, height=32, data=USER)
        if duplicate
        else Ref("cat", raw=0.9, width=16, height=8)
    )
    settings, stages, _retrieval = retrieval_setup(
        {cat: [first], hat: [Ref("hat", raw=0.85, width=8, height=8)]}
    )
    settings = settings.model_copy(update={"correction": edit_settings().correction})
    stages.settings = settings
    stages.canvas_cloud_reason = "withheld" if mode == "withheld" else None
    qwen = mode == "qwen_over_cap"
    family = "qwen_image" if qwen else "flux2"
    config = settings.reference_send.model_copy(
        update={
            "reference_long_side": None if qwen else 8,
            "max_pixels": 64,
            "size_multiple": 4,
            "size_policy": "per_reference",
        }
    )
    geometry = SourceGeometryBounds(min_side=4, max_side=64, max_pixels=64**2, size_multiple=4)
    if mode.endswith("without_reference_support"):
        envelope = EditSourceEnvelope(route_id="primary", geometry=geometry, max_aspect_error=0.02)
    elif mode == "missing_envelope":
        envelope = None
    else:
        envelope = EditSourceEnvelope(
            route_id="primary",
            geometry=geometry,
            max_aspect_error=0.02,
            reference_family=family,
            reference_settings=config,
            max_reference_images=3,
            max_total_reference_pixels=128,
        )
    if mode == "stale_plan":
        validate = GenerationPipelineService._validate_edit_reference_send

        async def recheck_saved_digest(self, run, *args):
            run.record[reference_dispatch.EDIT_REFERENCE_PLAN_SHA256] = "0" * 64
            await validate(self, run, *args)

        monkeypatch.setattr(
            GenerationPipelineService, "_validate_edit_reference_send", recheck_saved_digest
        )

    corrector = StubCorrector()
    service, _, _ = dated(
        tmp_path,
        settings,
        stages,
        corrector=corrector,
        edit_source_envelope=envelope,
        require_edit_source_envelope=mode == "missing_envelope",
    )
    user = mode in {"user_without_reference_support", "duplicate_blob"}
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PAIR,
                input_image=image(INPUT),
                n=1,
                allow_cloud=mode in {"withheld", "cloud_resize"},
                user_references=(image(USER),) if user else (),
            ),
            (INPUT, USER) if user else (INPUT,),
        )
        assert job.record.get("failure") == failure
        if failure is None:
            (handoff,) = corrector.calls
            assert handoff.edit_reference_plan is not None
            assert handoff.edit_reference_plan.references == ()
        else:
            assert not corrector.calls
    finally:
        await service.aclose()


@pytest.mark.parametrize("positions", [(), (1,)])
def test_real_cap_and_dispatch_keep_selected_plan_rows(positions: tuple[int, ...]) -> None:
    request, bindings, plan = _automatic_roster()
    picked = tuple(bindings[index] for index in positions)
    request = request.model_copy(
        update={
            "references": picked,
            "edits": tuple(
                edit.model_copy(
                    update={
                        "reference_ids": tuple(reference.reference_id for reference in picked),
                    }
                )
                for edit in request.edits
            ),
        }
    )
    capped, records = cap_request_references(request, _cap(128, multiple=4), planned=tuple(plan))
    assert capped.references == picked
    assert tuple(record.original_sha256 for record in records) == tuple(
        plan[index].original_sha256 for index in positions
    )

    receipts: list[reference_dispatch.EditDispatch] = []
    dispatch = reference_dispatch.EDIT_DISPATCH.set(("job", receipts.append))
    matched = reference_dispatch.validate_edit_reference_plan(capped.references, tuple(plan))
    assert matched == tuple(plan[index] for index in positions)
    roster = reference_dispatch.EDIT_REFERENCE_PLAN.set(matched)
    try:
        reference_dispatch.observe_edit_dispatch(picked)
    finally:
        reference_dispatch.EDIT_REFERENCE_PLAN.reset(roster)
        reference_dispatch.EDIT_DISPATCH.reset(dispatch)
    (receipt,) = receipts
    assert tuple(row.blob_sha256 for row in receipt.automatic) == tuple(
        plan[index].original_sha256 for index in positions
    )


def _automatic_roster():
    request = _two_reference_request(((16, 8), (8, 8)))
    automatic = []
    plan = []
    for reference in request.references:
        descriptor = reference.image.descriptor
        blob = AutoReferenceBlob(
            "job",
            "bundle",
            reference.reference_id,
            descriptor.sha256,
            descriptor.media_type.value,
            descriptor.size.width,
            descriptor.size.height,
            descriptor.byte_count,
            "authorization",
            "route",
        )
        automatic.append(
            reference.model_copy(update={"image": AutomaticReferenceImage(descriptor, blob)})
        )
        plan.append(
            reference_dispatch.PlannedEditReference(
                reference_id=reference.reference_id,
                automatic=True,
                original_sha256=descriptor.sha256,
                requirement_ids=reference.requirement_ids,
                sent_sha256=descriptor.sha256,
                sent_width=descriptor.size.width,
                sent_height=descriptor.size.height,
                sent_byte_count=descriptor.byte_count,
            )
        )
    return request, tuple(automatic), tuple(plan)


def test_roster_checks_order_authority_and_dispatch_membership() -> None:
    request, references, plan = _automatic_roster()
    validate = reference_dispatch.validate_edit_reference_plan
    mismatch = reference_dispatch.EditReferencePlanMismatchError
    with pytest.raises(mismatch):
        validate(tuple(reversed(references)), plan, original=True)
    with pytest.raises(mismatch):
        validate(references[1:], plan, required_ids=frozenset({plan[0].reference_id}))
    user_plan = (plan[0].model_copy(update={"automatic": False}), plan[1])
    with pytest.raises(mismatch):
        validate(references[1:], user_plan, original=True)
    with pytest.raises(mismatch):
        cap_request_references(
            request.model_copy(update={"references": ()}), _cap(128, multiple=4), planned=plan
        )
    token = reference_dispatch.EDIT_REFERENCE_PLAN.set(plan)
    try:
        with pytest.raises(mismatch):
            reference_dispatch.observe_edit_dispatch(references[1:])
    finally:
        reference_dispatch.EDIT_REFERENCE_PLAN.reset(token)


@pytest.mark.parametrize("keep_first", [True, False], ids=["one-of-two-users", "empty-with-user"])
def test_roster_refuses_an_unsent_user_tail(keep_first: bool) -> None:
    request, _, automatic_plan = _automatic_roster()
    user_plan = tuple(row.model_copy(update={"automatic": False}) for row in automatic_plan)
    planned = user_plan if keep_first else user_plan[:1]
    sent = request.references[:1] if keep_first else ()
    with pytest.raises(
        reference_dispatch.EditReferencePlanMismatchError,
        match=reference_dispatch.EDIT_REFERENCE_PLAN_MISMATCH,
    ):
        reference_dispatch.validate_edit_reference_plan(sent, planned, original=True)


def test_roster_refuses_an_unsent_required_automatic_tail() -> None:
    _, references, plan = _automatic_roster()
    with pytest.raises(
        reference_dispatch.EditReferencePlanMismatchError,
        match=reference_dispatch.EDIT_REFERENCE_PLAN_MISMATCH,
    ):
        reference_dispatch.validate_edit_reference_plan(
            references[:1], plan, original=True, required_ids=frozenset({plan[1].reference_id})
        )


def test_correction_sends_the_user_reference_when_an_automatic_candidate_is_unused() -> None:
    request, _, plan = _automatic_roster()
    original = request.references[0].image
    user = plan[0].model_copy(update={"automatic": False})
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=request.source.descriptor.sha256,
        ledger_sha256="1" * 64,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id="primary",
        references=(user, plan[1]),
    )
    result, received = _run(original.data, (16, 8), _cap(128, multiple=4), plan=binding)
    assert len(received) == 1, result.reason_codes
    assert tuple(reference.reference_id for reference in received[0].references) == (
        user.reference_id,
    )


def test_canvas_only_reference_is_kept_as_evidence_without_an_attachment(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support, refs=(Ref("canvas", raw=0.9),))
    (canvas,) = stored.built.blobs
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=canvas,
        ledger_sha256="1" * 64,
        bundle_sha256=None,
        canvas_sha256=canvas,
        route_id="primary",
        references=(),
    )
    _, prepared = _prepare(stored, replace(support, edit_reference_plan=binding), _resolved())
    assert prepared is not None
    assert prepared.bindings == ()
    assert prepared.overlay.assignments == ()
    assert len(prepared.overlay.identity_targets) == 1


@pytest.mark.asyncio
async def test_resume_refuses_a_plan_digest_without_its_roster(tmp_path: Path) -> None:
    crashed = await crash(
        tmp_path,
        at="accept",
        n=1,
        settings=edit_settings(),
        service_kwargs={
            "corrector": StubCorrector(),
        },
    )
    crashed.store.merge_record(
        crashed.job_id,
        expected_resumes=0,
        record_update={reference_dispatch.EDIT_REFERENCE_PLAN_SHA256: "0" * 64},
    )
    corrector = StubCorrector()
    service, _, _ = await restart(crashed, tmp_path, corrector=corrector)
    try:
        job = job_of(crashed)
        assert job.record["resumed_from"] == "verifying"
        assert job.record["correction"]["reason"] == "edit_reference_plan_mismatch"
        assert corrector.calls == []
    finally:
        await service.aclose()
