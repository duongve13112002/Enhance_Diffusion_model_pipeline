"""Reviewed edit reference rosters through CPU fixtures and labelled doubles."""

import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import reference_dispatch
from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.auto_reference_execution import attach_user_references
from image_correction.auto_references import planned_editor_entries
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import EditorReferenceBinding, EditRequest, ImagePayload
from image_correction.generation_pipeline import GenerationPipelineService, GenerationSubmission
from image_correction.generation_reference_send import (
    CAP_REFERENCE_SEND_DROPPED,
    REFERENCE_SIZE_MISMATCH,
)
from image_correction.generation_reference_verification import ReferenceVerifierError
from image_correction.generation_references import REFERENCE_VERIFICATION_UNAVAILABLE
from image_correction.generation_request_images import EditSourceEnvelope
from image_correction.reference_downscale import (
    REFERENCE_DOWNSCALE_UNSUPPORTED,
    cap_request_references,
)
from image_correction.reference_multipass import ReferencePass
from image_correction.reference_pass_execution import run_reference_passes
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.user_supplied_references import UserSuppliedReference
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.auto_reference_doubles import png as sample_png
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    USER,
    edit_settings,
    finish,
    image,
    png,
    sha,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_failures import PAIR, dated, retrieval_setup
from tests.unit.test_generation_reference_verification import verdicts
from tests.unit.test_generation_reference_verification_pipeline import (
    scripted,
    verifying_setup,
)
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_generation_retrieval import _keyword_set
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
        envelope = EditSourceEnvelope(
            route_id="primary",
            geometry=geometry,
            max_aspect_error=0.02,
            edit_source_orientation="preserve_bytes",
        )
    elif mode == "missing_envelope":
        envelope = None
    else:
        envelope = EditSourceEnvelope(
            route_id="primary",
            edit_source_orientation="preserve_bytes",
            geometry=geometry,
            max_aspect_error=0.02,
            reference_family=family,
            reference_settings=config,
            max_reference_images=3,
            max_total_reference_pixels=128,
        )
    if mode == "stale_plan":
        validate = GenerationPipelineService._validate_edit_reference_send

        async def recheck_saved_digest(
            self: GenerationPipelineService, run: Any, *args: Any
        ) -> None:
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


@pytest.mark.parametrize(
    "case",
    [
        "user_first",
        "user_unusable",
        "same_requirement",
        "last_sample",
        "verification",
        "verification_timeout",
        "mixed",
        "trim",
        "decode",
        "aggregate",
        "aggregate_tail",
        "aggregate_after_size",
        "aggregate_bytes",
        "user_pixels",
    ],
)
@pytest.mark.asyncio
async def test_edit_drop_evidence_and_bound_survivors(tmp_path: Path, case: str) -> None:
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    supplied = png(512, 512)
    store = Ref("large", raw=0.85, width=1024, height=1024)
    first = Ref("first", raw=0.9, width=512, height=512)
    refs = {cat: [first, store], hat: []}
    users: tuple[bytes, ...] = (supplied,)
    if case == "user_first":
        refs = {cat: [store], hat: []}
    elif case == "decode":
        refs = {cat: [Ref("huge", raw=0.85, width=2048, height=1024)], hat: []}
    elif case in {"aggregate", "aggregate_bytes"}:
        refs = {cat: [first], hat: []}
    elif case == "aggregate_tail":
        refs = {cat: [first], hat: [Ref("next", raw=0.85, width=512, height=512)]}
    elif case == "aggregate_after_size":
        # The higher-ranked sample fails size before the envelope excludes the next one.
        refs = {cat: [replace(store, raw=0.95), first], hat: []}
    elif case == "user_unusable":
        users = (supplied, USER)
    elif case == "mixed":
        refs = {cat: [first], hat: [store]}
    elif case == "last_sample":
        users = ()
        refs = {cat: [first], hat: [store]}
    elif case == "same_requirement":
        users = ()
    if case in {"verification", "verification_timeout"}:
        settings, stages = verifying_setup()
        if case == "verification":
            scripted(stages).answer = verdicts(R1="drop_conflict")
        else:
            scripted(stages).answer = lambda _ids, _call: ReferenceVerifierError("timeout")
    else:
        settings, stages, _ = retrieval_setup(refs)
    correction = edit_settings().correction
    if users:
        correction = correction.model_copy(update={"correct_when": "not_passed"})
    settings = settings.model_copy(update={"correction": correction})
    stages.settings = settings
    config = settings.reference_send.model_copy(
        update={
            "size_policy": "keep_first_size",
            "max_pixels": 1024**2,
            "max_decode_pixels": 1024**2,
            "reference_long_side": None,
            "size_multiple": 4,
        }
    )
    envelope = EditSourceEnvelope(
        route_id="primary",
        edit_source_orientation="preserve_bytes",
        geometry=SourceGeometryBounds(min_side=4, max_side=64, max_pixels=4096, size_multiple=4),
        max_aspect_error=0.02,
        reference_family="flux2",
        reference_settings=config,
        max_reference_images=1 if case == "trim" else 3,
        max_total_reference_pixels={
            "aggregate": 512**2,
            "aggregate_tail": 2 * 512**2,
            "aggregate_after_size": 512**2,
            "user_pixels": 512**2 - 1,
        }.get(case, 3 * 1024**2),
        editor_max_total_input_bytes=(
            len(INPUT) + len(supplied) if case == "aggregate_bytes" else None
        ),
    )
    corrector = StubCorrector()
    service, _, _ = dated(
        tmp_path, settings, stages, corrector=corrector, edit_source_envelope=envelope
    )
    try:
        job = await finish(
            service,
            GenerationSubmission(
                PAIR,
                n=1,
                input_image=image(INPUT),
                user_references=tuple(image(data) for data in users) or None,
            ),
            (INPUT, *users),
        )
        record = job.record
        if case == "user_pixels":
            assert record["failure"] == "edit_reference_envelope_exceeded"
            assert not corrector.calls
            return
        if case == "verification_timeout":
            assert REFERENCE_VERIFICATION_UNAVAILABLE in record["caps"]
        elif case == "trim":
            assert record["reference_payload"]["dropped"]["dropped_editor_reference_limit"] == 2
            assert "editor_reference_limit" in record["caps"]
        else:
            assert CAP_REFERENCE_SEND_DROPPED in record["caps"], record
        transport = record["edit_reference_send"]
        if case in {"trim", "verification", "verification_timeout"}:
            assert transport["dropped"] == []
            if case == "verification":
                assert record["reference_verification"]["verdicts"]["R1"] == "drop_conflict"
        elif case == "decode":
            assert transport["dropped"][0]["reason"] == REFERENCE_DOWNSCALE_UNSUPPORTED
        elif case == "aggregate_after_size":
            assert [
                (row["source_roster_index"], row["reason"]) for row in transport["dropped"]
            ] == [
                (1, REFERENCE_SIZE_MISMATCH),
                (2, "edit_reference_envelope_exceeded"),
            ]
        elif case.startswith("aggregate"):
            assert transport["dropped"][0]["reason"] == "edit_reference_envelope_exceeded"
            # User rows lead transport but follow the retrieved assets in the stored roster.
            assert transport["dropped"][0]["source_roster_index"] == len(transport["sent"])
        else:
            assert transport["dropped"][0]["reason"] == REFERENCE_SIZE_MISMATCH
        if case in {"user_unusable", "last_sample"}:
            assert record["failure"] == "edit_mandatory_reference_unusable"
            assert not corrector.calls
            if users:
                assert transport["dropped"][0]["original_sha256"] == sha(USER)
            return
        assert len(corrector.calls) == 1, record.get("correction", record.get("failure"))
        (handoff,) = corrector.calls
        plan = handoff.edit_reference_plan
        assert plan is not None and plan.sha256 == record["edit_reference_plan_sha256"]
        assert plan.bundle_sha256 == handoff.frozen_service_ids[1]
        assert [item.original_sha256 for item in plan.references] == [
            row["original_sha256"] for row in transport["sent"]
        ]
        assert [item.sent_width for item in plan.references] == [512] * len(plan.references)
        assert tuple(item.data for item in handoff.user_references) == users
        if users:
            assert plan.references[0].original_sha256 == sha(supplied)
            assert not plan.references[0].automatic
        if case == "trim":
            assert len(plan.references) == 1
        elif case in {
            "user_first",
            "verification",
            "verification_timeout",
            "decode",
            "aggregate",
            "aggregate_after_size",
            "aggregate_bytes",
        }:
            assert len(plan.references) == 1
            assert handoff.service_bundle_bytes is None and not handoff.reference_blobs
        else:
            assert len(plan.references) == len(users) + 1
            assert plan.references[-1].automatic
            assert plan.references[-1].requirement_ids == (cat,)
        assert len(stages.calls["accept_args"][0]["references"]) == sum(
            row.automatic for row in plan.references
        )
        assert not stages.calls.get("generate_args")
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


def _automatic_roster() -> tuple[
    EditRequest,
    tuple[EditorReferenceBinding, ...],
    tuple[reference_dispatch.PlannedEditReference, ...],
]:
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
    assert isinstance(original, ImagePayload)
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


def _planned_row(
    asset: str, data: bytes, *, automatic: bool
) -> reference_dispatch.PlannedEditReference:
    return reference_dispatch.PlannedEditReference(
        reference_id=asset,
        automatic=automatic,
        original_sha256=sha(data),
        requirement_ids=("q1",) if automatic else (),
        sent_sha256=sha(data),
        sent_width=4,
        sent_height=4,
        sent_byte_count=len(data),
    )


@pytest.mark.parametrize(
    ("kept", "user"),
    [
        ("first", False),
        ("second", False),
        ("both", False),
        ("first", True),
        ("second", True),
        ("both", True),
        ("neither", True),
    ],
)
@pytest.mark.parametrize("limit", [2, 3])
@pytest.mark.parametrize("passes", [False, True])
def test_bound_allocation_through_assembly(
    tmp_path: Path, user: bool, limit: int, kept: str, passes: bool
) -> None:
    support = _support()
    stored = Stored(
        tmp_path,
        support,
        refs=tuple(
            Ref(name, raw=score, width=size, height=size)
            for name, score, size in (
                ("hat-1", 0.9, 4 if kept in {"both", "first"} else 8),
                ("hat-2", 0.8, 4 if kept in {"both", "second"} else 8),
            )
        ),
    )
    rows = [
        _planned_row(
            entry.binding.reference_asset_id, stored.built.blobs[entry.blob.blob_id], automatic=True
        )
        for keyword in stored.built.bundle.keywords
        for entry in keyword.entries
        if entry.blob.width == 4
    ]
    if user:
        data = sample_png(99)
        supplied = UserSuppliedReference(sha(data), "image/png", "hat", data)
        support = attach_user_references(support, (supplied,), cloud_route=False)
        rows.insert(0, _planned_row(supplied.reference_id, data, automatic=False))
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=sha(support.source_bytes),
        ledger_sha256="1" * 64,
        bundle_sha256=stored.built.bundle.bundle_sha256,
        canvas_sha256=None,
        route_id="primary",
        references=tuple(rows[:limit]),
    )
    support = replace(support, edit_reference_plan=binding)
    resolved = _resolved(total_reference_limit=limit)
    expected = tuple(row.reference_id for row in binding.references)
    scope = None
    if passes:
        correction = resolved.settings.correction
        correction.review = SimpleNamespace(automatic_add=None)
        correction.references = correction.references.model_copy(
            update={
                "multipass": correction.references.multipass.model_copy(update={"enabled": True})
            }
        )
        # No split or refusal is needed even when the original reply would overflow.
        split = run_reference_passes(
            composer=None,  # type: ignore[arg-type]
            registry=stored.registry,
            authorization=stored.authorization,
            resolved=resolved,
            support=support,
            service_id="route-local",
            visual=None,  # type: ignore[arg-type]
            deadline_monotonic=time.monotonic() + 60,
            cancelled=lambda: False,
            select_transport_source=lambda *_: None,
        )
        assert split is None
        scope = ReferencePass("q1", (support.reviewed_plan.plan.edits[0].id,), expected, ())
    routed, prepared = _prepare(stored, support, resolved, reference_pass=scope)
    assert prepared is not None
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
        reference_pass=scope,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.edit_request is not None
    assert tuple(row.reference_id for row in work.edit_request.references) == expected
    originals = {row.original_sha256 for row in binding.references if row.automatic}
    assert all(target.blob_id in originals for target in prepared.overlay.identity_targets)
    assert prepared.overlay.assignments or not originals


@pytest.mark.parametrize("route", ["single-pass", "pass-planning", "pass-allocation"])
def test_edit_roster_refuses_store_id_with_wrong_original(tmp_path: Path, route: str) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    data = sample_png(99)
    supplied = UserSuppliedReference(sha(data), "image/png", "hat", data)
    support = attach_user_references(support, (supplied,), cloud_route=False)
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=sha(support.source_bytes),
        ledger_sha256="1" * 64,
        bundle_sha256=stored.built.bundle.bundle_sha256,
        canvas_sha256=None,
        route_id="primary",
        references=(
            _planned_row(supplied.reference_id, data, automatic=False),
            _planned_row("asset-hat-1", sample_png(98), automatic=True),
        ),
    )
    support = replace(support, edit_reference_plan=binding)
    resolved = _resolved()
    if route == "pass-planning":
        correction = resolved.settings.correction
        correction.review = SimpleNamespace(automatic_add=None)
        correction.references = correction.references.model_copy(
            update={
                "multipass": correction.references.multipass.model_copy(update={"enabled": True})
            }
        )
        with pytest.raises(
            reference_dispatch.EditReferencePlanMismatchError,
            match=r"^edit_reference_plan_mismatch$",
        ):
            run_reference_passes(
                composer=None,  # type: ignore[arg-type]
                registry=stored.registry,
                authorization=stored.authorization,
                resolved=resolved,
                support=support,
                service_id="route-local",
                visual=None,  # type: ignore[arg-type]
                deadline_monotonic=time.monotonic() + 60,
                cancelled=lambda: False,
                select_transport_source=lambda *_: None,
            )
        return
    scope = None
    if route == "pass-allocation":
        scope = ReferencePass(
            "q1",
            (support.reviewed_plan.plan.edits[0].id,),
            tuple(row.reference_id for row in binding.references),
            (),
        )
    with pytest.raises(
        reference_dispatch.EditReferencePlanMismatchError, match=r"^edit_reference_plan_mismatch$"
    ):
        _prepare(stored, support, resolved, reference_pass=scope)


@pytest.mark.parametrize("automatic", [False, True], ids=["user-kind", "other-keyword"])
def test_roster_checks_automatic_originals_across_the_frozen_bundle(automatic: bool) -> None:
    built = build_bundle([("q1", "hat", [Ref("hat-1")]), ("q2", "coat", [Ref("coat-1")])])
    binding = reference_dispatch.EditReferencePlan(
        source_sha256="1" * 64,
        ledger_sha256=built.bundle.ledger_sha256,
        bundle_sha256=built.bundle.bundle_sha256,
        canvas_sha256=None,
        route_id="primary",
        references=(_planned_row("asset-coat-1", sample_png(98), automatic=automatic),),
    )
    if automatic:
        with pytest.raises(
            reference_dispatch.EditReferencePlanMismatchError,
            match=r"^edit_reference_plan_mismatch$",
        ):
            planned_editor_entries(built.bundle, "q1", kept=None, edit_plan=binding)
    else:
        assert planned_editor_entries(built.bundle, "q2", kept=None, edit_plan=binding) == ()


@given(
    first=st.sampled_from(("unplanned", "match", "mismatch")),
    second=st.sampled_from(("unplanned", "match", "mismatch")),
)
def test_ready_edit_roster_includes_planned_assets_present_in_bundle(
    tmp_path_factory: pytest.TempPathFactory, first: str, second: str
) -> None:
    support = _support()
    stored = Stored(tmp_path_factory.mktemp("bound-roster"), support)
    data = sample_png(99)
    supplied = UserSuppliedReference(sha(data), "image/png", "hat", data)
    support = attach_user_references(support, (supplied,), cloud_route=False)
    absent = "asset-absent"
    rows = [_planned_row(supplied.reference_id, data, automatic=False)]
    entries = stored.built.bundle.keywords[0].entries
    for entry, mode in zip(entries, (first, second), strict=True):
        if mode == "unplanned":
            continue
        original = stored.built.blobs[entry.blob.blob_id] if mode == "match" else sample_png(98)
        row = _planned_row(entry.binding.reference_asset_id, original, automatic=True)
        # A transport transform can change the sent digest without changing the original.
        rows.append(row.model_copy(update={"sent_sha256": sha(sample_png(97))}))
    rows.append(_planned_row(absent, sample_png(96), automatic=True))
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=sha(support.source_bytes),
        ledger_sha256=stored.built.bundle.ledger_sha256,
        bundle_sha256=stored.built.bundle.bundle_sha256,
        canvas_sha256=None,
        route_id="primary",
        references=tuple(rows),
    )
    support = replace(support, edit_reference_plan=binding)
    resolved = _resolved(total_reference_limit=3)
    try:
        routed, _ = _prepare(stored, support, resolved)
    except reference_dispatch.EditReferencePlanMismatchError as error:
        assert "mismatch" in (first, second)
        assert str(error) == reference_dispatch.EDIT_REFERENCE_PLAN_MISMATCH
        return
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.edit_request is not None
    assert tuple(row.reference_id for row in work.edit_request.references) == tuple(
        row.reference_id for row in binding.references if row.reference_id != absent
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
