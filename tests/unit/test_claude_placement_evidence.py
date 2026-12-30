"""Claude placement refusal with a scripted SDK and an actual test ledger (R-242, R-261, R-267)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.audit_receipt import AuditExecutionReceiptV2
from image_correction.audit_service import AuditExecutionError
from image_correction.claude_call_ledger import ClaudeLedgerError
from image_correction.claude_client import ClaudePlacementRequest, ClaudeRejectedPlacementError
from image_correction.requirement_planner import PlannerProviderError
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_cloud_audit_features as cloud
from tests.unit.audit_provider_rig import claude_audit, reader_settings
from tests.unit.claude_fixtures import DUMMY_KEY
from tests.unit.test_free_region_votes import added_object_case
from tests.unit.test_openai_added_object_audit import _without_anchor

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]


def _case(root: Path, *, samples: int = 0, malformed: str | None = None) -> tuple[Any, Any, str]:
    invoked, replies, limits = added_object_case(root, samples=samples, x01="none")
    text = _without_anchor(replies[2]) if malformed is None else malformed
    audit = cloud.build(
        "claude",
        root,
        invoked,
        [*replies[:2], text],
        placement=replace(limits, max_schema_repairs=0),
    )
    return invoked, audit, hashlib.sha256(text.encode()).hexdigest()


def _refuses(audit: Any, invoked: Any, code: str, reply_digest: str) -> None:
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == code
    assert len(audit.sdk_calls()) == 3
    assert all(artifact.sha256 != reply_digest for artifact in refused.value.artifacts)


@pytest.mark.parametrize("samples", [0, 1])
@pytest.mark.parametrize(
    "defect", ["absent", "foreign_owner", "wrong_reply", "no_images", "duplicate_image", "size"]
)
def test_a_readable_placement_refusal_needs_its_own_complete_proof(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, samples: int, defect: str
) -> None:
    invoked, audit, reply_digest = _case(project_tmp, samples=samples)
    stage = audit.extra["stage"]
    original = stage.complete

    async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await original(request, *args, **kwargs)
        except ClaudeRejectedPlacementError as proof:
            assert isinstance(request, ClaudePlacementRequest)
            if defect == "absent":
                raise PlannerProviderError(proof.outcome, response_sha256=reply_digest) from None
            if defect == "foreign_owner":
                proof.proof_owner = object()
            elif defect == "wrong_reply":
                proof.response_sha256 = hashlib.sha256(b"another response").hexdigest()
            else:
                (manifest,) = proof.image_manifests
                proof.image_manifests = {
                    "no_images": (),
                    "duplicate_image": (manifest, manifest),
                    "size": (
                        dict(manifest)
                        | {
                            "original_bytes": manifest["original_bytes"] + 1,
                            "bytes": manifest["bytes"] + 1,
                        },
                    ),
                }[defect]
            raise

    monkeypatch.setattr(stage, "complete", changed)
    _refuses(audit, invoked, "response_validation_failed", reply_digest)
    assert audit.ledger_rows() == [("audit", "succeeded")] * 3


@settings(max_examples=6, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(other_picture=st.binary(min_size=1, max_size=32))
def test_placement_proof_rejects_an_arbitrary_other_original(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, other_picture: bytes
) -> None:
    with TemporaryDirectory(dir=project_tmp) as directory, monkeypatch.context() as patch:
        invoked, audit, reply_digest = _case(Path(directory))
        stage = audit.extra["stage"]
        original = stage.complete

        async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                return await original(request, *args, **kwargs)
            except ClaudeRejectedPlacementError as proof:
                (manifest,) = proof.image_manifests
                digest = hashlib.sha256(other_picture).hexdigest()
                assert digest != manifest["original_sha256"]
                proof.image_manifests = (dict(manifest) | {"original_sha256": digest},)
                raise

        patch.setattr(stage, "complete", changed)
        _refuses(audit, invoked, "response_validation_failed", reply_digest)


def test_two_concurrent_placements_cannot_exchange_their_proofs(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    barrier = Barrier(2)
    proofs: dict[str, ClaudeRejectedPlacementError] = {}

    def job(name: str, other: str) -> tuple[Any, Any, str]:
        root = project_tmp / name
        root.mkdir()
        invoked, audit, reply_digest = _case(root)
        stage = audit.extra["stage"]
        original = stage.complete

        async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                return await original(request, *args, **kwargs)
            except ClaudeRejectedPlacementError as proof:
                proofs[name] = proof
                barrier.wait(timeout=10)
                assert proof.call_id != proofs[other].call_id
                assert proof.image_manifests == proofs[other].image_manifests
                raise proofs[other] from None

        monkeypatch.setattr(stage, "complete", changed)
        return audit, invoked, reply_digest

    jobs = (job("first", "second"), job("second", "first"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(_refuses, audit, invoked, "response_validation_failed", digest)
            for audit, invoked, digest in jobs
        ]
        for result in results:
            result.result(timeout=20)


def test_a_reader_reservation_does_not_vouch_for_a_placement_refusal(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    text = _without_anchor(replies[2])
    audit = claude_audit(
        project_tmp,
        [*replies[:2], text],
        configured=reader_settings(),
        placement=replace(limits, max_schema_repairs=0),
    )
    stage = audit.extra["stage"]
    original = stage.complete

    async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(request, ClaudePlacementRequest):
            request = replace(request, role="reader")
        return await original(request, *args, **kwargs)

    monkeypatch.setattr(stage, "complete", changed)
    _refuses(
        audit, invoked, "response_validation_failed", hashlib.sha256(text.encode()).hexdigest()
    )
    assert audit.ledger_rows() == [("audit", "succeeded")] * 2 + [("reader", "succeeded")]


@pytest.mark.parametrize("failure", ["settle", "write_evidence", "close"])
def test_placement_proof_cannot_escape_failed_cleanup(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    invoked, audit, reply_digest = _case(project_tmp)
    ledger, stage = audit.extra["ledger"], audit.extra["stage"]
    settle, write_evidence, close = ledger.asettle, stage._write_evidence, audit.fake.close

    async def failed_settlement(*args: Any) -> None:
        if len(audit.sdk_calls()) == 3:
            raise ClaudeLedgerError()
        await settle(*args)

    def failed_write(*args: Any) -> None:
        if len(audit.sdk_calls()) == 3:
            raise OSError("test-owned failed evidence write")
        write_evidence(*args)

    async def failed_close() -> None:
        await close()
        if len(audit.sdk_calls()) == 3:
            raise OSError("test-owned failed close")

    if failure == "settle":
        monkeypatch.setattr(ledger, "asettle", failed_settlement)
        code = "audit_ledger_refused"
    elif failure == "write_evidence":
        monkeypatch.setattr(stage, "_write_evidence", failed_write)
        code = "audit_provider_failure"
    else:
        monkeypatch.setattr(audit.fake, "close", failed_close)
        code = "audit_provider_failure"
    _refuses(audit, invoked, code, reply_digest)


@pytest.mark.parametrize(
    ("samples", "cross_thread", "provider_failure"),
    [
        pytest.param(0, True, False, id="source-cross-thread"),
        pytest.param(1, True, False, id="sample-cross-thread"),
        pytest.param(0, False, False, id="source-same-thread"),
        pytest.param(1, False, False, id="sample-same-thread"),
        pytest.param(0, True, True, id="unrelated-failure"),
    ],
)
def test_cancel_at_the_settled_placement_handoff(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    samples: int,
    cross_thread: bool,
    provider_failure: bool,
) -> None:
    invoked, audit, reply_digest = _case(project_tmp, samples=samples)
    stage = audit.extra["stage"]
    original = stage.complete
    request_id = invoked.request.request_id
    at_handoff = Event()
    cancelled = Event()
    adapters: list[Any] = []

    def cancel_active_audit() -> None:
        assert at_handoff.wait(10)
        audit.service.cancel(request_id)
        cancelled.set()

    async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await original(request, *args, **kwargs)
        except ClaudeRejectedPlacementError:
            assert audit.ledger_rows() == [("audit", "succeeded")] * 3
            adapters.append(audit.service._active_clients[request_id])
            assert adapters[0]._active is not None
            at_handoff.set()
            if not cross_thread:
                cancel_active_audit()
            assert cancelled.wait(10)
            if provider_failure:
                raise OSError("test-owned unrelated provider failure") from None
            raise

    monkeypatch.setattr(stage, "complete", changed)
    code = "audit_provider_failure" if provider_failure else "audit_cancelled"
    with ThreadPoolExecutor(max_workers=1) as pool:
        cancellation = pool.submit(cancel_active_audit) if cross_thread else None
        try:
            _refuses(audit, invoked, code, reply_digest)
        finally:
            if cancellation is not None:
                cancellation.result(timeout=10)

    assert cancelled.is_set() and audit.fake.closed
    assert adapters[0]._active is None and request_id not in audit.service._active_clients
    assert audit.ledger_rows() == [("audit", "succeeded")] * 3


def test_completed_placement_proof_keeps_its_outcome_when_closed_after_release(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, audit, reply_digest = _case(project_tmp)
    stage = audit.extra["stage"]
    original = stage.complete
    request_id = invoked.request.request_id
    closed_after_release = False

    async def changed(request: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await original(request, *args, **kwargs)
        except ClaudeRejectedPlacementError:
            adapter = audit.service._active_clients[request_id]
            lock = adapter._lock
            assert adapter._active is not None

            class CancelAfterRelease:
                def __enter__(self) -> None:
                    lock.acquire()

                def __exit__(self, *_: object) -> None:
                    nonlocal closed_after_release
                    lock.release()
                    if adapter._active is None and not closed_after_release:
                        closed_after_release = True
                        audit.service.cancel(request_id)

            monkeypatch.setattr(adapter, "_lock", CancelAfterRelease())
            raise

    monkeypatch.setattr(stage, "complete", changed)
    execution = audit.service.audit(invoked)
    assert closed_after_release
    assert execution.placement_proposal is None
    assert any(artifact.sha256 == reply_digest for artifact in execution.raw_response_artifacts)
    assert cloud.verify(audit, invoked, execution).stages[-1] == "placement"


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("cancel", "audit_cancelled"),
        ("timeout", "audit_deadline_exceeded"),
        ("other_model", "model_mismatch"),
        ("credential", "audit_reply_credential_in_reply"),
    ],
)
def test_only_the_verified_complete_reply_can_support_review(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fault: str, code: str
) -> None:
    escaped = "".join(f"\\u{ord(letter):04x}" for letter in DUMMY_KEY)
    invoked, audit, reply_digest = _case(
        project_tmp, malformed=f'{{"extra":"{escaped}"' if fault == "credential" else None
    )
    create = audit.fake.create

    async def changed(**kwargs: Any) -> Any:
        response = await create(**kwargs)
        if len(audit.sdk_calls()) == 3:
            if fault == "cancel":
                raise asyncio.CancelledError
            if fault == "timeout":
                raise TimeoutError
            if fault == "other_model":
                response.model = "test-owned-other-model"
        return response

    monkeypatch.setattr(audit.fake, "create", changed)
    _refuses(audit, invoked, code, reply_digest)


def test_retagged_placement_proof_names_the_dispatched_source_image(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, audit, reply_digest = _case(project_tmp, samples=1)
    stage = audit.extra["stage"]
    original = stage.complete
    slot_id = "test-owned-placement-slot"

    async def retagged(request: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(request, ClaudePlacementRequest):
            request = replace(request, call_id=slot_id)
        return await original(request, *args, **kwargs)

    monkeypatch.setattr(stage, "complete", retagged)
    execution = audit.service.audit(invoked)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    cloud.verify(audit, invoked, execution)
    call = receipt.calls[2]
    assert call.call_id_sha256 == hashlib.sha256(slot_id.encode()).hexdigest()
    assert call.response_sha256 == reply_digest

    (picture,) = [
        block["source"]
        for block in audit.sdk_calls()[2]["messages"][0]["content"]
        if block["type"] == "image"
    ]
    sent = base64.b64decode(picture["data"], validate=True)
    assert call.image_transfers is not None
    (transferred,) = call.image_transfers
    assert transferred.transfer_sha256 == hashlib.sha256(sent).hexdigest()
    assert transferred.transfer_bytes == len(sent)

    directory = project_tmp / stage.settings.evidence_directory
    records = [json.loads(path.read_bytes()) for path in directory.glob("claude-*.json")]
    (provider_evidence,) = [record for record in records if record["call_id"] == slot_id]
    assert provider_evidence["state"] == "succeeded"
    assert provider_evidence["request_sha256"] == call.request_sha256
    provider_receipt = provider_evidence["receipt"]
    assert provider_receipt["response_identity_verified"] is True
    assert provider_receipt["response_sha256"] == reply_digest
    (provider_image,) = provider_receipt["images"]
    assert provider_image["transfer_sha256"] == transferred.transfer_sha256
