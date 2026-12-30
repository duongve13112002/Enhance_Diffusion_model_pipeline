"""Paid-attempt and exact image-wire contracts with an offline OpenAI transport double."""

from __future__ import annotations

import asyncio
import base64
import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import gemini_correction_route, openai_images_correction_route
from image_correction.audit_receipt import (
    GeneratedSourceDispatch,
    GeneratedSourceProof,
    LiveGeneratedSource,
)
from image_correction.candidate_coordinator import CandidateExecutionContext
from image_correction.config import CorrectionStoreSettings, ResolvedRuntimeSettings
from image_correction.correction_jobs import (
    CorrectionJobState,
    CorrectionStoreLimits,
    DurableCorrectionJob,
)
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    PipelineStatus,
    SupportStatus,
)
from image_correction.correction_runtime import CorrectionRequestAssets, DurableCorrectionRuntime
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    EditorReferenceBinding,
    EditorResult,
    EditRequest,
    ReferenceSupport,
)
from image_correction.editor_projection import editor_requirements, preservation_bindings
from image_correction.image_transfer import ImageTransferLog
from image_correction.openai_edit_reference_media import (
    EXACT_USER_ROSTER,
    OPENAI_EDIT_REFERENCE_BINDING,
    OPENAI_EDIT_REFERENCE_STORE_BUSY,
    EditReferenceMedia,
    LiveEditReferenceMedia,
    preflight_edit_reference_media,
)
from image_correction.openai_visual_verifier import OpenAIVisualTransport
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_settings import OpenAIVlmSettings
from image_correction.user_supplied_references import (
    USER_REFERENCE_ROLE,
    USER_REFERENCE_ROLE_DESCRIPTION,
    UserSuppliedReference,
)
from image_correction.verification_contracts import FrozenPreservationGoal, FrozenRequirement
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    VisualEvidenceStore,
    build_visual_verification_request,
    visual_pipeline_verifier_from_settings,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
    observation_prompt,
)
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_openai_edit_reference_media import (
    JOB,
    VISION,
    observation,
    picture,
    preflight,
    verified_assets,
    wire,
)
from tests.unit.test_openai_visual_verifier import (  # noqa: F401  (credential_double is a fixture)
    EDIT,
    _content,
    _ledger,
    _sample,
    credential_double,
    raw_profile,
    requests,
    resolved_profile,
)
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_visual_composition import _editor_inputs, _review_bundle

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")
THREAD_TIMEOUT_SECONDS = 30


def stage_candidate(
    runtime: DurableCorrectionRuntime, assets: CorrectionRequestAssets
) -> DurableCorrectionJob:
    submission = runtime.submit(
        assets.request,
        actor_id="fixture-actor",
        source_bytes=assets.source_bytes,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="fixture-active-editor",
        evaluated_at=datetime.now(UTC),
    )
    runtime.store_user_references(JOB, assets.user_references)
    job = submission.job
    for state in (
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ):
        job = runtime.store.transition(JOB, state, expected_etag=job.etag)
    return job


def exact_profile(
    root: Path,
    media: EditReferenceMedia,
    edit: VisualVerificationRequest,
    *,
    chat: bool,
    dynamic_source: bool = False,
) -> ResolvedRuntimeSettings:
    _edit, generated = requests()
    raw = raw_profile(generate=False, chat=chat)
    block = raw["openai_vlm"]
    block["edit_verifier"]["reference_media"] = "exact_user_roster"
    max_images = 2 + len(media.receipts)
    block["capability"]["vision"]["max_images"] = max_images
    raw["verification"]["max_images"] = max_images
    raw["vlm_backends"]["picture"]["capabilities"]["max_images"] = max_images
    return resolved_profile(
        root,
        raw,
        edit=edit,
        generated=generated,
        dynamic_source=dynamic_source,
        reference_receipts=media.receipts,
    )


def ledger_states(ledger: OpenAILedger, job_id: str) -> list[tuple[int, str]]:
    with ledger._transaction() as connection:
        rows = connection.execute(
            "SELECT ordinal, state, logical_id, charged, reply_sha256, call_id "
            "FROM openai_attempts WHERE job=? ORDER BY ordinal",
            (job_id,),
        ).fetchall()
    assert len({row[2] for row in rows}) == bool(rows)
    assert len({row[5] for row in rows}) == len(rows)
    for _, state, _, charged, reply, _ in rows:
        assert Fraction(charged) > 0
        assert (reply is not None) == (state == "settled")
    return [(ordinal, state) for ordinal, state, *_ in rows]


@pytest.mark.parametrize("invalid_timeout", [None, 0])
def test_correction_store_busy_timeout_is_required_and_positive(
    invalid_timeout: int | None,
) -> None:
    raw = raw_profile(generate=False)["correction"]["store"]
    if invalid_timeout is None:
        del raw["busy_timeout_ms"]
    else:
        raw["busy_timeout_ms"] = invalid_timeout
    with pytest.raises(ValidationError, match="busy_timeout_ms"):
        CorrectionStoreSettings.model_validate(raw)


def test_reference_mode_is_required_only_by_the_edit_verifier() -> None:
    active = raw_profile(generate=False)["openai_vlm"]
    missing = {key: value for key, value in active.items() if key != "edit_verifier"}
    with pytest.raises(ValidationError, match="explicit reference media"):
        OpenAIVlmSettings.model_validate(missing)
    with pytest.raises(ValidationError, match="reference_media"):
        OpenAIVlmSettings.model_validate(active | {"edit_verifier": {"reference_media": "auto"}})
    inactive = raw_profile(edit=False)["openai_vlm"]
    assert "edit_verifier" not in OpenAIVlmSettings.model_validate(inactive).grant()
    with pytest.raises(ValidationError, match="explicit reference media"):
        OpenAIVlmSettings.model_validate(inactive | {"edit_verifier": active["edit_verifier"]})


@pytest.mark.parametrize(
    ("mode", "vision_max", "accepted"),
    [
        ("exact_user_roster", 3, True),
        ("source_candidate_only", 3, False),
        ("exact_user_roster", 2, False),
    ],
)
def test_registered_edit_grant_enforces_reference_mode_and_vision_capacity(
    project_tmp: Path, mode: str, vision_max: int, accepted: bool
) -> None:
    refs = (picture(13),)
    media = preflight(verified_assets(refs))
    assert media is not None
    _, generation = requests()
    raw = raw_profile(generate=False)
    block = raw["openai_vlm"]
    block["edit_verifier"]["reference_media"] = mode
    block["capability"]["vision"]["max_images"] = vision_max
    raw["verification"]["max_images"] = vision_max
    raw["vlm_backends"]["picture"]["capabilities"]["max_images"] = vision_max
    resolved = resolved_profile(
        project_tmp,
        raw,
        edit=observation(refs),
        generated=generation,
        reference_receipts=media.receipts,
    )
    settings = resolved.settings.openai_vlm
    assert settings is not None
    if accepted:
        grant = settings.registered(resolved.project_paths)["edit", media.original_sha256]
        assert grant.receipts(EDIT)[2:] == media.receipts
    else:
        with pytest.raises(ValueError, match="exceeds its enabled media scope"):
            settings.registered(resolved.project_paths)


@pytest.mark.asyncio
async def test_correction_writer_guards_the_active_exact_request(project_tmp: Path) -> None:
    refs = (picture(13),)
    assets = verified_assets(refs)
    media = preflight(assets)
    assert media is not None
    marker = project_tmp / "test-distinct-ledger"
    marker.touch()
    runtime = composed_runtime(project_tmp, allow_cloud=True)
    try:
        job = stage_candidate(runtime, assets)
        store = runtime.store
        dispatch = GeneratedSourceDispatch(
            marker, time.monotonic() + 10, media.byte_count, lambda: False
        )

        def recheck() -> bool:
            refreshed = runtime.load_request_assets(
                JOB, cloud_editor=False, evaluated_at=datetime.now(UTC)
            )
            return preflight(refreshed) == media

        def competing_writer() -> int:
            with store._connection(nonblocking=True) as connection:
                try:
                    connection.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as locked:
                    assert locked.sqlite_errorcode == sqlite3.SQLITE_BUSY
                    return sqlite3.SQLITE_BUSY
                connection.execute("ROLLBACK")
                return sqlite3.SQLITE_OK

        with ThreadPoolExecutor(max_workers=1) as competitor:
            with store.guard_edit_reference_dispatch(
                JOB, job.request_sha256, dispatch, recheck
            ) as active:
                assert active is True
                assert competitor.submit(competing_writer).result(timeout=5) == sqlite3.SQLITE_BUSY
            assert competitor.submit(competing_writer).result(timeout=5) == sqlite3.SQLITE_OK
        with store.guard_edit_reference_dispatch(JOB, "0" * 64, dispatch, recheck) as foreign:
            assert foreign is False
        store.request_cancel(JOB, expected_etag=job.etag)
        with store.guard_edit_reference_dispatch(
            JOB, job.request_sha256, dispatch, recheck
        ) as cancelled:
            assert cancelled is False
    finally:
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("blocked_check", "past_deadline"),
    [(None, False), (1, False), (2, False), (1, True), (2, True)],
    ids=["free", "short-before-debit", "short-before-send", "deadline-debit", "deadline-send"],
)
async def test_exact_reference_dispatch_waits_for_the_correction_writer(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    blocked_check: int | None,
    past_deadline: bool,
) -> None:
    refs = (picture(13),)
    assets = verified_assets(refs)
    media = preflight(assets)
    assert media is not None
    edit = observation(refs)
    resolved = exact_profile(project_tmp, media, edit, chat=True)
    runtime = composed_runtime(project_tmp, allow_cloud=True)
    try:
        job = stage_candidate(runtime, assets)
        store = runtime.store
        configured_ms = 10_000 if past_deadline else 800
        limits = CorrectionStoreLimits.model_validate(
            store._limits.model_dump() | {"busy_timeout_ms": configured_ms}
        )
        monkeypatch.setattr(store, "_limits", limits)
        connected_waits: list[int] = []
        checks = 0
        held = threading.Event()
        reserving = threading.Event()
        release = threading.Event()
        open_connection = store._connection

        @contextmanager
        def observe_connection(
            *, nonblocking: bool = False, busy_timeout_ms: int | None = None
        ) -> Iterator[sqlite3.Connection]:
            with open_connection(
                nonblocking=nonblocking, busy_timeout_ms=busy_timeout_ms
            ) as connection:
                if busy_timeout_ms is not None:
                    connected_waits.append(connection.execute("PRAGMA busy_timeout").fetchone()[0])
                if blocked_check == checks and (busy_timeout_ms is not None or nonblocking):
                    connection.set_trace_callback(
                        lambda sql: reserving.set() if sql == "BEGIN IMMEDIATE" else None
                    )
                yield connection

        monkeypatch.setattr(store, "_connection", observe_connection)

        def hold_writer() -> None:
            with store._write_transaction():
                held.set()
                assert reserving.wait(THREAD_TIMEOUT_SECONDS)
                # Keep the competing job active as the reference guard tries to reserve.
                if past_deadline:
                    assert release.wait(THREAD_TIMEOUT_SECONDS)
                    while (remaining := deadline - time.monotonic()) > 0:
                        time.sleep(remaining)
                else:
                    release.wait(0.05)

        def recheck() -> bool:
            current = runtime.load_request_assets(
                JOB, cloud_editor=False, evaluated_at=datetime.now(UTC)
            )
            return preflight(current) == media

        with ThreadPoolExecutor(max_workers=1) as writer:

            @contextmanager
            def guard(
                expected: EditReferenceMedia, dispatch: GeneratedSourceDispatch
            ) -> Iterator[bool]:
                nonlocal checks
                assert expected == media
                checks += 1
                contender = writer.submit(hold_writer) if checks == blocked_check else None
                try:
                    if contender is not None:
                        assert held.wait(THREAD_TIMEOUT_SECONDS)
                    with store.guard_edit_reference_dispatch(
                        JOB, job.request_sha256, dispatch, recheck
                    ) as current:
                        yield current
                finally:
                    if contender is not None:
                        if past_deadline or not reserving.is_set():
                            reserving.set()
                            release.set()
                        contender.result(timeout=THREAD_TIMEOUT_SECONDS)

            transport = OpenAIVisualTransport(
                resolved,
                role=EDIT,
                job_id=JOB,
                original_sha256=media.original_sha256,
                allow_cloud=True,
                evidence_store=VisualEvidenceStore(),
                transfers=ImageTransferLog(),
                source_sha256=media.source_sha256,
                dispatch_is_active=lambda: True,
                edit_references=LiveEditReferenceMedia(media, guard),
            )
            verifier = VisualVerifier(
                project_tmp, visual_verifier_settings_from_runtime(resolved.settings), transport
            )
            response = json.dumps(_content(observation_prompt(edit).response_schema))
            calls = mock_sdk(monkeypatch, [_sample(True, response)], chat=True)
            ledger = _ledger(resolved, EDIT, "edit")
            assert transport.verification_slot_refusal() is None
            if past_deadline:
                deadline = time.monotonic() + 2
                with pytest.raises(VisualVerifierError) as refused:
                    await verifier.verify_live(edit, deadline_monotonic=deadline)
                assert refused.value.reason == OPENAI_EDIT_REFERENCE_STORE_BUSY
                assert checks == blocked_check
                assert not calls
                assert ledger_states(ledger, JOB) == (
                    [(0, "dispatched")] if blocked_check == 2 else []
                )
                assert all(0 < wait < configured_ms for wait in connected_waits)
            else:
                report = await verifier.verify_live(edit)
                assert report.provenance.verifier_provider_id == "openai"
                assert len(calls) == 1
                assert ledger_states(ledger, JOB) == [(0, "settled")]
                assert connected_waits == [configured_ms, configured_ms]
            with store._connection(nonblocking=True) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("ROLLBACK")
    finally:
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
@pytest.mark.parametrize("loss_at", [None, 3, 4], ids=["settled", "retry-debit", "retry-send"])
async def test_exact_reference_retry_keeps_wire_and_rechecks_roster(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, loss_at: int | None
) -> None:
    refs = (picture(13), picture(29))
    media = preflight(verified_assets(refs))
    assert media is not None
    edit = observation(refs)
    resolved = exact_profile(project_tmp, media, edit, chat=chat)
    checks = 0
    releases = 0

    @contextmanager
    def guard(expected: EditReferenceMedia, _dispatch: GeneratedSourceDispatch) -> Iterator[bool]:
        nonlocal checks, releases
        assert expected == media
        checks += 1
        try:
            yield checks != loss_at
        finally:
            releases += 1

    transport = OpenAIVisualTransport(
        resolved,
        role=EDIT,
        job_id=JOB,
        original_sha256=media.original_sha256,
        allow_cloud=True,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        source_sha256=media.source_sha256,
        dispatch_is_active=lambda: True,
        edit_references=LiveEditReferenceMedia(media, guard),
    )
    verifier = VisualVerifier(
        project_tmp, visual_verifier_settings_from_runtime(resolved.settings), transport
    )
    response = json.dumps(_content(observation_prompt(edit).response_schema))
    calls = mock_sdk(monkeypatch, [429, _sample(chat, response)], chat=chat)
    ledger = _ledger(resolved, EDIT, "edit")
    if loss_at is None:
        report = await verifier.verify_live(edit)
        assert report.provenance.verifier_provider_id == "openai"
        first, second = calls
        assert first["metadata"]["binding"] != second["metadata"]["binding"]
        assert {key: value for key, value in first.items() if key != "metadata"} == {
            key: value for key, value in second.items() if key != "metadata"
        }
        assert ledger_states(ledger, JOB) == [(0, "dispatched"), (1, "settled")]
    else:
        with pytest.raises(VisualVerifierError) as refused:
            await verifier.verify_live(edit)
        assert refused.value.reason == OPENAI_EDIT_REFERENCE_BINDING
        assert len(calls) == 1
        expected = [(0, "dispatched")]
        if loss_at == 4:
            expected.append((1, "dispatched"))
        assert ledger_states(ledger, JOB) == expected
    assert checks == releases == (loss_at or 4)
    assert_wire_images(calls[0], wire(edit), chat=chat)


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("loss", [None, "before-debit", "before-send", "cancel-before-debit"])
async def test_exact_user_images_need_a_current_guard_on_both_wires(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, loss: str | None
) -> None:
    refs = (picture(13), picture(29))
    media = preflight(verified_assets(refs))
    assert media is not None
    edit = observation(refs)
    resolved = exact_profile(project_tmp, media, edit, chat=chat)
    checks: list[GeneratedSourceDispatch] = []
    cancelled = False

    @contextmanager
    def guard(expected: EditReferenceMedia, dispatch: GeneratedSourceDispatch) -> Iterator[bool]:
        nonlocal cancelled
        assert expected == media
        checks.append(dispatch)
        if loss == "cancel-before-debit":
            cancelled = True
        yield loss != "before-debit" and (loss != "before-send" or len(checks) == 1)

    transport = OpenAIVisualTransport(
        resolved,
        role=EDIT,
        job_id=JOB,
        original_sha256=media.original_sha256,
        allow_cloud=True,
        source_sha256=media.source_sha256,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        dispatch_is_active=lambda: not cancelled,
        edit_references=LiveEditReferenceMedia(media, guard),
    )
    settings = visual_verifier_settings_from_runtime(resolved.settings)
    verifier = VisualVerifier(project_tmp, settings, transport)
    response = json.dumps(_content(observation_prompt(edit).response_schema))
    calls = mock_sdk(monkeypatch, [_sample(chat, response)], chat=chat)
    ledger = _ledger(resolved, EDIT, "edit")
    assert transport.verification_slot_refusal() is None
    if loss == "cancel-before-debit":
        with pytest.raises(VisualVerifierError) as refused:
            await verifier.verify_live(edit)
        assert refused.value.code == "openai_verifier_request_refused"
    elif loss is not None:
        with pytest.raises(VisualVerifierError) as refused:
            await verifier.verify_live(edit)
        assert refused.value.reason == OPENAI_EDIT_REFERENCE_BINDING
    else:
        await verifier.verify_live(edit)

    assert len(checks) == (1 if loss in {"before-debit", "cancel-before-debit"} else 2)
    assert ledger.reservations(JOB) == (0 if loss in {"before-debit", "cancel-before-debit"} else 1)
    if loss is not None:
        assert not calls
        return
    (body,) = calls
    assert_wire_images(body, wire(edit), chat=chat)


def assert_wire_images(
    body: dict[str, Any], images: tuple[ProviderImage, ...], *, chat: bool
) -> None:
    parts = body["messages"][1]["content"] if chat else body["input"][0]["content"]
    assert len(parts) == 1 + 2 * len(images)
    for index, image in enumerate(images):
        label, part = parts[1 + 2 * index : 3 + 2 * index]
        assert label["text"] == image.label
        url = part["image_url"]["url"] if chat else part["image_url"]
        assert url.partition(",")[0] == f"data:{image.mime_type};base64"
        assert base64.b64decode(url.partition(",")[2], validate=True) == image.data


@pytest.mark.parametrize("roster", ["approved", "reordered", "changed"])
def test_correction_pipeline_verifies_the_exact_editor_roster(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, roster: str
) -> None:
    context, base, candidate, technical, plan = _editor_inputs()
    authority = _review_bundle(plan)
    refs = (picture(13), picture(29))
    assets = verified_assets(refs)
    source = base.source.descriptor
    assets = replace(
        assets,
        request=assets.request.model_copy(
            update={
                "request_id": authority.job_id,
                "original_prompt": context.original_prompt,
                "source_image_id": source.image_id,
                "source_sha256": source.sha256,
                "source_size": source.size,
            }
        ),
        source_record=replace(
            assets.source_record,
            job_id=authority.job_id,
            sha256=source.sha256,
            size_bytes=source.byte_count,
        ),
        source_bytes=base.source.data,
    )
    media = preflight_edit_reference_media(
        assets,
        job_id=authority.job_id,
        mode=EXACT_USER_ROSTER,
        deployment_allows_cloud=True,
        max_images=4,
        vision=VISION,
    )
    assert media is not None
    planned = plan.plan.edits
    requirements, _ = editor_requirements(plan.plan, planned)
    preservation, _ = preservation_bindings(planned)
    region = base.regions[0].model_copy(
        update={"region_id": plan.plan.regions[0].id, "edit_ids": (planned[0].id,)}
    )
    edit = base.edits[0].model_copy(
        update={
            "edit_id": planned[0].id,
            "region_ids": (region.region_id,),
            "preservation_ids": tuple(item.preservation_id for item in preservation),
            "change_instruction": planned[0].change_instruction,
        }
    )

    def editor_request(pictures: tuple[UserSuppliedReference, ...]) -> EditRequest:
        references = tuple(
            EditorReferenceBinding(
                reference_id=observed.reference_id,
                image=observed.image,
                role=USER_REFERENCE_ROLE,
                role_description=USER_REFERENCE_ROLE_DESCRIPTION,
                requirement_ids=edit.requirement_ids,
                edit_ids=(edit.edit_id,),
                region_ids=(region.region_id,),
                do_not_transfer=base.references[0].do_not_transfer,
            )
            for observed in observation(pictures).references
        )
        assigned = edit.model_copy(
            update={"reference_ids": tuple(ref.reference_id for ref in references)}
        )
        capabilities = base.capabilities.model_copy(
            update={"reference_support": ReferenceSupport.MULTIPLE, "max_reference_images": 2}
        )
        return base.model_copy(
            update={
                "requirements": requirements,
                "preservation": preservation,
                "regions": (region,),
                "edits": (assigned,),
                "references": references,
                "capabilities": capabilities,
            }
        )

    approved = editor_request(refs)
    expected = build_visual_verification_request(
        context,
        approved,
        candidate,
        technical,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
    )
    resolved = exact_profile(project_tmp, media, expected, chat=True)
    calls = mock_sdk(
        monkeypatch,
        [_sample(True, json.dumps(_content(observation_prompt(expected).response_schema)))],
        chat=True,
    )

    @contextmanager
    def guard(
        roster_media: EditReferenceMedia, _dispatch: GeneratedSourceDispatch
    ) -> Iterator[bool]:
        yield roster_media == media

    visual = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=plan,
        authority=authority,
        allow_cloud=True,
        escalation_job_id=authority.job_id,
        dispatch_cancel_requested=lambda: False,
        openai_edit_references=LiveEditReferenceMedia(media, guard),
    )
    editor_calls: list[EditRequest] = []
    checked: list[tuple[EditorReferenceBinding, ...]] = []
    real_check = EditReferenceMedia.require_editor_references

    def record_check(
        self: EditReferenceMedia, references: tuple[EditorReferenceBinding, ...]
    ) -> None:
        checked.append(references)
        real_check(self, references)

    monkeypatch.setattr(EditReferenceMedia, "require_editor_references", record_check)

    def editor_double(request: EditRequest, _instruction: object) -> EditorResult:
        editor_calls.append(request)
        return candidate

    sent = approved
    if roster == "reordered":
        sent = editor_request(refs[::-1])
    elif roster == "changed":
        sent = editor_request((refs[0], picture(41)))
    try:
        outcome = CorrectionPipeline(
            editor=editor_double,
            technical_verifier=lambda _request, _result: technical,
            visual_verifier=visual,
            capability_preflight=lambda _request: (),
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(
            CorrectionPipelineInput(
                job_id=authority.job_id,
                reviewed_plan=plan,
                config_sha256=plan.provenance.config_sha256,
                support_status=SupportStatus.READY,
                edit_request=sent,
                user_reference_ids=tuple(reference.reference_id for reference in sent.references),
                requirements=(FrozenRequirement(requirement_id="q1", mandatory=True),),
                preservation_goals=tuple(
                    FrozenPreservationGoal(preservation_id=item.preservation_id, mandatory=True)
                    for item in preservation
                ),
                requested_preservation_mode="semantic",
                preservation_strategy=NATIVE_ONLY_PRESERVATION.name,
            )
        )
    finally:
        visual.close()
    assert len(editor_calls) == 1, outcome.reason_codes
    assert checked == [editor_calls[0].references]
    ledger = _ledger(resolved, EDIT, "edit")
    if roster == "approved":
        assert outcome.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, outcome.reason_codes
        assert len(calls) == 1
        assert_wire_images(calls[0], wire(expected), chat=True)
        assert ledger_states(ledger, authority.job_id) == [(0, "settled")]
    else:
        assert outcome.status is PipelineStatus.NEEDS_REVIEW, outcome.reason_codes
        assert OPENAI_EDIT_REFERENCE_BINDING in outcome.reason_codes
        assert not calls
        assert ledger_states(ledger, authority.job_id) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("loss", [None, "source", "references"])
async def test_generated_source_and_exact_reference_guards_share_one_ordered_admission(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, loss: str | None
) -> None:
    refs = (picture(19),)
    media = preflight(verified_assets(refs))
    assert media is not None
    edit = observation(refs)
    resolved = exact_profile(project_tmp, media, edit, chat=True, dynamic_source=True)
    _, generation = requests()
    proof = GeneratedSourceProof(
        JOB,
        media.source_sha256,
        "fixture-parent",
        generation_prompt_sha256(generation.original_prompt),
    )
    active: GeneratedSourceDispatch | None = None
    trace: list[str] = []

    @contextmanager
    def source_guard(
        expected: GeneratedSourceProof, dispatch: GeneratedSourceDispatch
    ) -> Iterator[bool]:
        nonlocal active
        assert expected == proof
        assert active is None
        active = dispatch
        trace.append("source-enter")
        try:
            yield loss != "source" or trace.count("source-enter") == 1
        finally:
            trace.append("source-exit")
            active = None

    @contextmanager
    def reference_guard(
        expected: EditReferenceMedia, dispatch: GeneratedSourceDispatch
    ) -> Iterator[bool]:
        assert expected == media
        assert active is dispatch
        trace.append("reference-enter")
        try:
            yield loss != "references" or trace.count("reference-enter") == 1
        finally:
            trace.append("reference-exit")

    transport = OpenAIVisualTransport(
        resolved,
        role=EDIT,
        job_id=JOB,
        original_sha256=media.original_sha256,
        allow_cloud=True,
        source_sha256=media.source_sha256,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        dispatch_is_active=lambda: True,
        edit_references=LiveEditReferenceMedia(media, reference_guard),
        generated_source=LiveGeneratedSource(proof, lambda _: True, source_guard),
    )
    verifier = VisualVerifier(
        project_tmp, visual_verifier_settings_from_runtime(resolved.settings), transport
    )
    response = json.dumps(_content(observation_prompt(edit).response_schema))
    calls = mock_sdk(monkeypatch, [_sample(True, response)], chat=True)
    both = ["source-enter", "reference-enter", "reference-exit", "source-exit"]
    if loss is None:
        await verifier.verify_live(edit)
        assert trace == both * 2
        assert len(calls) == 1
    else:
        with pytest.raises(VisualVerifierError) as refused:
            await verifier.verify_live(edit)
        reason = (
            "openai_verifier_source_provenance_required"
            if loss == "source"
            else OPENAI_EDIT_REFERENCE_BINDING
        )
        assert refused.value.reason == reason
        assert trace == both + (["source-enter", "source-exit"] if loss == "source" else both)
        assert not calls
    assert _ledger(resolved, EDIT, "edit").reservations(JOB) == 1


@pytest.mark.parametrize("route_kind", ["images-edit", "gemini"])
@pytest.mark.parametrize("cancel_in_store", [False, True])
def test_reviewed_route_binds_verifier_to_its_durable_reference_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, route_kind: str, cancel_in_store: bool
) -> None:
    """Use real route and verifier admission, stopping at the synthetic composer boundary."""

    class ComposerReachedError(Exception):
        """The synthetic candidate stopped after exercising the admitted verifier."""

    refs = (picture(13), picture(29))
    assets = verified_assets(refs)
    media = preflight(assets)
    assert media is not None
    edit = observation(refs)
    images = route_kind == "images-edit"
    resolved = exact_profile(project_tmp, media, edit, chat=images)
    runtime = composed_runtime(project_tmp, allow_cloud=True)
    try:
        job = stage_candidate(runtime, assets)
        current = runtime.load_request_assets(
            JOB, cloud_editor=not images, evaluated_at=datetime.now(UTC)
        )
        capabilities = SimpleNamespace(capability_id="fixture-capability")
        authorization = SimpleNamespace(
            authorization_id="fixture-reviewed-authorization",
            job_id=JOB,
            capability_id=capabilities.capability_id,
            request_sha256=job.request_sha256,
            visual_context=SimpleNamespace(
                source_sha256=media.source_sha256, original_prompt_sha256=media.original_sha256
            ),
            support_request=SimpleNamespace(
                policy=current.request.policy,
                capabilities=capabilities,
                evidence=None,
                reviewed_plan=SimpleNamespace(
                    provenance=SimpleNamespace(source_sha256=media.source_sha256),
                ),
            ),
        )
        registry = SimpleNamespace(
            for_job_route=lambda _job_id, _service_id: authorization,
            validate_destination_now=lambda *_args, **_kwargs: None,
            resolve_authority=lambda _authorization: SimpleNamespace(
                job_id=JOB, generated_source=None
            ),
        )
        if images:
            route_module = openai_images_correction_route
            executor_type = openai_images_correction_route.OpenAIImagesCorrectionRouteExecutor
        else:
            route_module = gemini_correction_route
            executor_type = gemini_correction_route.GeminiCorrectionRouteExecutor
        executor = object.__new__(executor_type)
        executor.__dict__.update(
            _resolved=resolved,
            _runtime_loader=lambda: runtime,
            _registry=registry,
            _capabilities=capabilities,
            _service_id=route_kind,
            _cloud_editor=False,
            _source_geometry=object(),
            _editor_placed_only=False,
            _transport_slots=SimpleNamespace(wake=lambda: None),
            _lock=threading.Lock(),
            _calls={},
            _sam_client_factory=lambda: SimpleNamespace(segment=lambda *_: (), close=lambda: None),
            _controls_changed=lambda _context: False,
            _attempts_agree=lambda _context: True,
        )
        response = json.dumps(_content(observation_prompt(edit).response_schema))
        calls = mock_sdk(monkeypatch, [_sample(images, response)], chat=images)
        verifiers: list[PipelineVisualVerifier] = []
        compose_visual = route_module.visual_pipeline_verifier_from_settings

        def capture_visual(*args: object, **kwargs: object) -> PipelineVisualVerifier:
            verifier = compose_visual(*args, **kwargs)  # type: ignore[arg-type]
            verifiers.append(verifier)
            return verifier

        def inspect_admitted_composer(**_kwargs: object) -> None:
            (verifier,) = verifiers
            if cancel_in_store:
                # The route's separate in-memory flags remain active. The correction writer
                # must refuse based on the committed durable cancellation.
                runtime.store.request_cancel(JOB, expected_etag=job.etag)
                with pytest.raises(VisualVerifierError) as refused:
                    asyncio.run(verifier._verifier.verify_live(edit))
                assert refused.value.reason == OPENAI_EDIT_REFERENCE_BINDING
            else:
                asyncio.run(verifier._verifier.verify_live(edit))
            raise ComposerReachedError

        monkeypatch.setattr(route_module, "visual_pipeline_verifier_from_settings", capture_visual)
        monkeypatch.setattr(route_module, "ReviewedCorrectionComposer", inspect_admitted_composer)
        deadline = time.monotonic() + 20
        execution = resolved.settings.execution
        context = CandidateExecutionContext(
            job_id=JOB,
            ordinal=0,
            service_id=route_kind,
            capability_id=capabilities.capability_id,
            authorization_id=authorization.authorization_id,
            support_deadline_monotonic=deadline,
            deadline_monotonic=deadline,
            max_logical_calls=1,
            max_safe_transport_attempts=1,
            retry_ambiguous_outcomes=False,
            gpu_ids=execution.gpu_ids,
            max_gpu_workers=execution.max_gpu_workers,
            cancel_requested=lambda: False,
            dispatch_cancel_requested=lambda: False,
        )
        with pytest.raises(ComposerReachedError):
            executor.execute(context)
        assert not executor._calls
        expected = 0 if cancel_in_store else 1
        assert len(calls) == expected
        assert _ledger(resolved, EDIT, "edit").reservations(JOB) == expected
    finally:
        asyncio.run(runtime.close())
