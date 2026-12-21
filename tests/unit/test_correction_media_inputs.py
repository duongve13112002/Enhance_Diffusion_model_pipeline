"""Correction dispatch evidence through synthetic bytes and labelled transport/store doubles."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import auto_reference_access
from image_correction.candidate_coordinator import _result_summary
from image_correction.composite_transport import _sent_reference
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobStore
from image_correction.generation_correction import _stored_correction_media
from image_correction.generation_media_authority import (
    CorrectionMediaInputs,
    external_media_permitted,
)
from image_correction.reference_dispatch import (
    EDIT_DISPATCH,
    EditDispatch,
    bind_edit_media,
    observe_edit_dispatch,
)
from image_correction.reference_downscale import cap_request_references
from image_correction.reference_pass_execution import (
    DISPATCHING_PASS_PHASES,
    EDIT_ROUND_PHASE,
    EDIT_ROUND_WHOLE_PHASE,
    IDENTITY_PHASE,
    PASS_PHASE,
    VERIFICATION_PASS_PHASES,
    WHOLE_PHASE,
    _persist_pass,
)
from tests.support.generation_media import fixture_media_authority
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_edit_reference_roster import _automatic_roster
from tests.unit.test_reference_downscale import (
    _cap,
    _png,
    _reference_replay,
    _reference_request,
    _run,
)
from tests.unit.test_reference_pass_execution import EditorDouble, execute, pass_reports


class RecordedStoreDouble:
    """Durable report records with independent artifact digests and attempt owners."""

    def __init__(
        self,
        job_id: str,
        source_sha: str,
        result_sha: str,
        reports: Sequence[dict[str, Any]],
        *,
        unindexed: Sequence[dict[str, Any]] = (),
    ) -> None:
        self.artifacts = [
            SimpleNamespace(
                artifact_id="source",
                kind=CorrectionArtifactKind.SOURCE_IMAGE,
                sha256=source_sha,
                job_id=job_id,
            ),
            SimpleNamespace(
                artifact_id="result",
                kind=CorrectionArtifactKind.RAW_CANDIDATE,
                sha256=result_sha,
                job_id=job_id,
            ),
        ]
        self.rows: list[Any] = []
        self.data: dict[str, bytes] = {}
        for index, report in enumerate((*reports, *unindexed)):
            artifact_id = f"report-{index}"
            encoded = json.dumps(report, separators=(",", ":"), sort_keys=True).encode()
            digest = hashlib.sha256(encoded).hexdigest()
            self.data[artifact_id] = encoded
            self.artifacts.append(
                SimpleNamespace(
                    artifact_id=artifact_id,
                    kind=CorrectionArtifactKind.FINAL_REPORT,
                    sha256=digest,
                    job_id=job_id,
                )
            )
            if index < len(reports):
                self.rows.append(
                    SimpleNamespace(
                        job_id=job_id, result_artifact_id=artifact_id, result_sha256=digest
                    )
                )

    def candidates_for_job(self, _job_id: str) -> tuple[Any, ...]:
        return tuple(self.rows)

    def read_artifact(self, artifact_id: str) -> bytes:
        return self.data[artifact_id]

    def proof(self, job_id: str, source_sha: str, result_sha: str) -> CorrectionMediaInputs | None:
        return _stored_correction_media(
            cast(CorrectionJobStore, self),
            job_id,
            self.artifacts,
            source_sha,
            frozenset({result_sha}),
        )


def _candidate_allowed(proof: Any, digest: str) -> bool:
    return external_media_permitted(
        proof, job_id="gen", prompt_sha256="f" * 64, references=(), candidate=digest
    )


@pytest.mark.parametrize(
    "change",
    [
        "none",
        "missing_source",
        "missing_origin",
        "dispatch_count",
        "wrong_source",
        "wrong_job",
        "wrong_result",
        "tampered_report",
        "missing_attempt",
        "unrecorded_send",
        "zero_call_preflight",
        "zero_call_control",
    ],
)
def test_real_correction_report_requires_complete_bound_dispatches(change: str) -> None:
    reference = _png((32, 32))
    result, requests = _run(reference, (32, 32), _cap(256), record_dispatch=True)
    report = _result_summary(result, composite_artifact_id=None)
    assert result.final_candidate is not None
    candidate_sha = result.final_candidate.descriptor.sha256
    source_sha = requests[0].source.descriptor.sha256
    original_sha = hashlib.sha256(reference).hexdigest()
    derivative_sha = requests[0].references[0].image.descriptor.sha256
    reports = [deepcopy(report)]
    edited = cast(dict[str, Any], reports[0])
    receipt = edited["reference_dispatch_receipts"][0]
    if change == "missing_source":
        del receipt["source_original_sha256"]
    elif change == "missing_origin":
        del receipt["user"][0]["original_sha256"]
    elif change == "dispatch_count":
        edited["reference_payload"]["dispatches"] += 1
    elif change == "wrong_source":
        receipt["source_original_sha256"] = "0" * 64
    elif change == "wrong_job":
        edited["job_id"] = "other"
    elif change == "wrong_result":
        edited["candidate"]["sha256"] = "0" * 64
    elif change in {"unrecorded_send", "zero_call_preflight", "zero_call_control"}:
        reports.append(
            {
                "job_id": result.job_id,
                "status": "failed",
                "terminal_stage": "preflight" if change == "zero_call_preflight" else "edit",
                "candidate": None,
                "reason_codes": (
                    ["execution_control_failed"] if change == "zero_call_control" else []
                ),
            }
        )
    store = RecordedStoreDouble(result.job_id, source_sha, candidate_sha, reports)
    if change == "tampered_report":
        store.data["report-0"] += b" "
    elif change == "missing_attempt":
        store.rows.clear()
    proof = store.proof(result.job_id, source_sha, candidate_sha)
    if change in {"none", "zero_call_preflight", "zero_call_control"}:
        assert proof is not None
        assert proof.references == ((original_sha, derivative_sha),)
        assert proof.sources == ((source_sha, source_sha),)
        assert proof.user_reference_digests == frozenset({original_sha})
        bound = fixture_media_authority("gen", "f" * 64).with_correction_inputs(proof)
        assert not _candidate_allowed(bound, original_sha)
        assert not _candidate_allowed(bound, derivative_sha)
        assert _candidate_allowed(bound, candidate_sha)
    else:
        assert proof is None


class RecordingEditor(EditorDouble):
    def __call__(self, request: Any, instruction: Any) -> Any:
        observe_edit_dispatch(request.references, source_sha256=request.source.descriptor.sha256)
        return super().__call__(request, instruction)


def test_actual_multipass_report_protects_every_pass_and_distinguishes_legacy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, editor, _, _, _ = execute(monkeypatch, editor=RecordingEditor())
    assert result.final_candidate is not None
    summary = _result_summary(result, composite_artifact_id=None)
    source_sha = editor.requests[0].source.descriptor.sha256
    result_sha = result.final_candidate.descriptor.sha256
    separate = pass_reports(editor)
    assert separate
    store = RecordedStoreDouble(
        result.job_id, source_sha, result_sha, [summary], unindexed=separate
    )
    proof = store.proof(result.job_id, source_sha, result_sha)
    assert proof is not None
    assert {sent for _, sent in proof.sources} == {
        request.source.descriptor.sha256 for request in editor.requests
    }
    assert {sent for _, sent in proof.references} == {
        ref.image.descriptor.sha256 for request in editor.requests for ref in request.references
    }
    legacy = cast(dict[str, Any], deepcopy(summary))
    legacy["multipass"][0]["reference_dispatch_receipts"][0].pop("source_sha256")
    store = RecordedStoreDouble(result.job_id, source_sha, result_sha, [legacy], unindexed=separate)
    assert store.proof(result.job_id, source_sha, result_sha) is None
    corrupted = deepcopy(separate)
    del corrupted[0]["result"]["reference_dispatch_receipts"][0]["source_sha256"]
    store = RecordedStoreDouble(
        result.job_id, source_sha, result_sha, [summary], unindexed=corrupted
    )
    assert store.proof(result.job_id, source_sha, result_sha) is None


_SAME_PHASES = {PASS_PHASE: PASS_PHASE, WHOLE_PHASE: WHOLE_PHASE, IDENTITY_PHASE: IDENTITY_PHASE}


def _relabelled_pass_proofs(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., CorrectionMediaInputs | None]:
    """Proof of the real multipass reports with their phases relabelled (one run per test).

    ``strip`` removes the receipts of the verification reports, which only a
    verification-only phase may lack.
    """
    result, editor, _, _, _ = execute(monkeypatch, editor=RecordingEditor())
    assert result.final_candidate is not None
    summary = _result_summary(result, composite_artifact_id=None)
    source_sha = editor.requests[0].source.descriptor.sha256
    result_sha = result.final_candidate.descriptor.sha256
    separate = pass_reports(editor)
    assert {PASS_PHASE, WHOLE_PHASE} <= {item["phase"] for item in separate} <= set(_SAME_PHASES)

    def proof(labels: dict[str, Any], *, strip: bool = False) -> CorrectionMediaInputs | None:
        relabelled = deepcopy(separate)
        for item in relabelled:
            if strip and item["phase"] in VERIFICATION_PASS_PHASES:
                item["result"].pop("reference_dispatch_receipts", None)
                item["result"].pop("reference_payload", None)
            item["phase"] = labels[item["phase"]]
        store = RecordedStoreDouble(
            result.job_id, source_sha, result_sha, [summary], unindexed=relabelled
        )
        return store.proof(result.job_id, source_sha, result_sha)

    return proof


def test_edit_round_reports_give_the_same_proof_as_pass_reports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # QA2-1: edit_rounds.py persists the same receipts under its own round phases.
    proof = _relabelled_pass_proofs(monkeypatch)
    expected = proof(_SAME_PHASES)
    assert expected is not None
    rounds = {
        PASS_PHASE: EDIT_ROUND_PHASE,
        WHOLE_PHASE: EDIT_ROUND_WHOLE_PHASE,
        IDENTITY_PHASE: EDIT_ROUND_WHOLE_PHASE,
    }
    assert proof(rounds) == expected


def test_edit_round_whole_is_verification_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # A verification report without receipts is proven only under a verification-only phase.
    proof = _relabelled_pass_proofs(monkeypatch)
    expected = proof(_SAME_PHASES)
    assert expected is not None
    assert proof(_SAME_PHASES, strip=True) == expected
    assert proof({**_SAME_PHASES, WHOLE_PHASE: EDIT_ROUND_WHOLE_PHASE}, strip=True) == expected
    assert proof({**_SAME_PHASES, WHOLE_PHASE: EDIT_ROUND_PHASE}, strip=True) is None
    assert proof({**_SAME_PHASES, WHOLE_PHASE: PASS_PHASE}, strip=True) is None
    assert not DISPATCHING_PASS_PHASES & VERIFICATION_PASS_PHASES


def test_unknown_pass_report_phase_gives_no_proof(monkeypatch: pytest.MonkeyPatch) -> None:
    proof = _relabelled_pass_proofs(monkeypatch)
    assert proof(_SAME_PHASES) is not None
    for relabel in (PASS_PHASE, WHOLE_PHASE):
        for unknown in ("edit_round_partial", "Pass", "edit_round ", "", None, 1):
            assert proof({**_SAME_PHASES, relabel: unknown}) is None, (relabel, unknown)


def test_pass_report_writer_refuses_an_unknown_phase() -> None:
    with pytest.raises(ValueError, match="unknown pass report phase"):
        _persist_pass(cast(Any, SimpleNamespace()), cast(Any, None), 1, phase="edit_round_partial")


def test_bound_automatic_sibling_in_failed_attempt_is_protected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, requests = _run(_png((32, 32)), (32, 32), _cap(256), record_dispatch=True)
    assert result.final_candidate is not None
    source_sha = requests[0].source.descriptor.sha256
    result_sha = result.final_candidate.descriptor.sha256
    summary = _result_summary(result, composite_artifact_id=None)
    request, automatic, _ = _automatic_roster()
    # Labelled store/registry doubles provide owned bytes to the real transform and re-read.
    owned = {row.image.descriptor.sha256: row.image.data for row in request.references}
    registered = {row.image for row in automatic}

    def validate(use: str, image: Any) -> None:
        assert use == "fixture-use" and image in registered

    def register(use: str, prior: Any, derived: Any) -> None:
        validate(use, prior)
        registered.add(derived)

    registry = SimpleNamespace(
        validate_auto_reference_image=validate,
        register_auto_reference_transform=register,
        store=SimpleNamespace(
            read_auto_reference_image=lambda _, **kwargs: owned[kwargs["blob_sha256"]]
        ),
    )
    scope = SimpleNamespace(
        registry=registry, use="fixture-use", lease="fixture-lease", consumer=lambda: None
    )
    monkeypatch.setattr(auto_reference_access, "_scope", lambda: scope)
    monkeypatch.setattr(auto_reference_access, "_admitted", lambda _: True)
    request = request.model_copy(update={"references": automatic})
    assert request.source.descriptor.sha256 == source_sha
    sent, records = cap_request_references(request, _cap(32, multiple=4, policy="per_reference"))
    assert all(record.downscaled for record in records)
    receipts: list[EditDispatch] = []
    token = EDIT_DISPATCH.set((result.job_id, receipts.append))
    try:
        observe_edit_dispatch(sent.references, source_sha256=source_sha)
    finally:
        EDIT_DISPATCH.reset(token)
    receipt = bind_edit_media(
        receipts[0],
        original=request,
        reviewed=request,
        sent=sent,
        source_original_sha256=source_sha,
        records=records,
    )
    assert all(row.original_sha256 is not None for row in receipt.automatic)
    failed = {
        "job_id": result.job_id,
        "status": "failed",
        "terminal_stage": "edit",
        "candidate": None,
        "reference_payload": {"dispatches": 1},
        "reference_dispatch_receipts": [asdict(receipt) | {"event_id": receipt.event_id.hex}],
    }
    store = RecordedStoreDouble(result.job_id, source_sha, result_sha, [summary, failed])
    proof = store.proof(result.job_id, source_sha, result_sha)
    assert proof is not None
    granted, denied = receipt.automatic
    assert granted.original_sha256 and granted.sent_sha256 and denied.sent_sha256
    bound = fixture_media_authority(
        "gen", "f" * 64, references=(granted.original_sha256,)
    ).with_correction_inputs(proof)
    assert _candidate_allowed(bound, granted.sent_sha256)
    assert not _candidate_allowed(bound, denied.sent_sha256)


def test_composite_then_reference_cap_binds_reviewed_origin_and_both_derivatives() -> None:
    data = _png((64, 64))
    reviewed = _reference_request(_reference_replay(), data, (64, 64))
    strategy = replace(_strategy(), max_resolution=32, max_image_pixels=4096)
    prepared = reviewed.model_copy(
        update={"references": (_sent_reference(reviewed.references[0], strategy, 4),)}
    )
    sent, records = cap_request_references(prepared, _cap(256))
    receipts: list[EditDispatch] = []
    token = EDIT_DISPATCH.set(("job", receipts.append))
    source = reviewed.source.descriptor.sha256
    try:
        observe_edit_dispatch(sent.references, source_sha256=source)
    finally:
        EDIT_DISPATCH.reset(token)
    bound = bind_edit_media(
        receipts[0],
        reviewed=reviewed,
        original=prepared,
        sent=sent,
        source_original_sha256=source,
        records=records,
    )
    (reference,) = bound.user
    assert reference.original_sha256 == hashlib.sha256(data).hexdigest()
    assert reference.prepared_sha256 == prepared.references[0].image.descriptor.sha256
    assert reference.sent_sha256 == sent.references[0].image.descriptor.sha256
    assert len({reference.original_sha256, reference.prepared_sha256, reference.sent_sha256}) == 3
    mismatched = bind_edit_media(
        replace(receipts[0], source_sha256="a" * 64),
        reviewed=reviewed,
        original=prepared,
        sent=sent,
        source_original_sha256=source,
        records=records,
    )
    assert mismatched.source_original_sha256 is None
    assert mismatched.user[0].original_sha256 is None


def test_known_source_resize_keeps_candidate_permission_specific_to_origin() -> None:
    source, resized, result = "1" * 64, "2" * 64, "3" * 64
    inputs = CorrectionMediaInputs(
        "correction", source, frozenset({result}), (), ((source, resized),)
    )
    open_proof = fixture_media_authority("gen", "f" * 64).with_correction_inputs(inputs)
    assert _candidate_allowed(open_proof, resized)
    assert resized not in open_proof.reference_digests
    denied = fixture_media_authority("gen", "f" * 64, unavailable=(source,))
    denied = denied.with_correction_inputs(inputs)
    assert not _candidate_allowed(denied, resized)
    assert _candidate_allowed(denied, result)


def test_user_reference_collision_cannot_borrow_the_automatic_reference_grant() -> None:
    source, granted, derivative, result = "1" * 64, "2" * 64, "3" * 64, "4" * 64
    authority = fixture_media_authority("gen", "f" * 64, references=(granted,))
    inputs = CorrectionMediaInputs(
        "correction",
        source,
        frozenset({result}),
        ((granted, derivative),),
        ((source, source),),
        frozenset({granted}),
    )
    bound = authority.with_correction_inputs(inputs)
    assert not _candidate_allowed(bound, granted)
    assert not _candidate_allowed(bound, derivative)
    assert _candidate_allowed(bound, result)


@given(reverse=st.booleans(), source_granted=st.booleans(), user_collision=st.booleans())
def test_correction_input_aliases_preserve_all_origin_restrictions(
    reverse: bool, source_granted: bool, user_collision: bool
) -> None:
    granted, unknown, user, derivative, next_source, fresh = (str(i) * 64 for i in range(1, 7))
    authority = fixture_media_authority("gen", "f" * 64, references=(granted,))
    authority = authority.with_candidate_input(unknown, unknown, user_source=source_granted)
    aliases = ((granted, derivative), (unknown, derivative))
    if user_collision:
        aliases += ((user, derivative),)
    if reverse:
        aliases = tuple(reversed(aliases))
    inputs = CorrectionMediaInputs(
        "correction",
        unknown,
        frozenset({fresh}),
        aliases,
        ((derivative, next_source), (unknown, fresh)),
        frozenset({user}) if user_collision else frozenset(),
    )
    bound = authority.with_correction_inputs(inputs)
    assert not _candidate_allowed(bound, derivative)
    assert not _candidate_allowed(bound, next_source)
    assert not _candidate_allowed(bound, unknown)
    assert not _candidate_allowed(bound, fresh)
    assert _candidate_allowed(bound, "9" * 64)
