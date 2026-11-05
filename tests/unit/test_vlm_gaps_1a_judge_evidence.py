"""Decision 555 (1A) part C: evidence binds a cloud judge to its receipt (pre-mortem C1-C9).

Labelled doubles only; no provider is called.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.auto_reference_judge_receipt import KIND_AUDIT, KIND_NEGATION
from tests.unit.test_auto_references import BUILT, _evidence, _outcome
from tests.unit.test_vlm_gaps_1a_judge_receipt import call, digest, receipt_payload

REPLY = hashlib.sha256(b"audit-reply").hexdigest()


def local_payload() -> dict[str, Any]:
    outcomes = (_outcome("K1", "req-hat", edit_ids=("edit-1",)),)
    payload = _evidence(outcomes).model_dump(mode="python")
    payload.update(
        audit_calls=1,
        audit_response_sha256s=(REPLY,),
        audit_template_sha256=digest("audit-template"),
    )
    return payload


def planning_receipt(**changes: Any) -> dict[str, Any]:
    entry = call(KIND_AUDIT, 1)
    entry["response_sha256"] = REPLY
    payload = receipt_payload([entry])
    payload["ledger_sha256"] = BUILT.bundle.ledger_sha256
    payload.update(changes)
    return payload


def cloud_payload(**changes: Any) -> dict[str, Any]:
    payload = local_payload()
    payload.update(destination="cloud", judge_receipt=planning_receipt())
    payload.update(changes)
    return payload


def load(payload: dict[str, Any]) -> AutoReferenceEvidence:
    return AutoReferenceEvidence.model_validate(payload)


def test_local_evidence_has_no_receipt_and_dumps_none() -> None:
    evidence = load(local_payload())
    assert evidence.judge_receipt is None
    assert "judge_receipt" not in evidence.model_dump(mode="json")


def test_cloud_evidence_with_a_matching_receipt_loads_and_round_trips() -> None:
    evidence = load(cloud_payload())
    assert evidence.judge_receipt is not None
    assert load(evidence.model_dump(mode="json")) == evidence


def test_stripped_receipt_refused_when_the_destination_is_cloud() -> None:
    payload = cloud_payload()
    del payload["judge_receipt"]
    with pytest.raises(ValidationError, match="judge receipt"):
        load(payload)


def test_receipt_on_a_local_destination_is_refused() -> None:
    with pytest.raises(ValidationError, match="judge receipt"):
        load({**local_payload(), "judge_receipt": planning_receipt()})


def test_cloud_judge_evidence_cannot_claim_the_local_destination() -> None:
    payload = cloud_payload()
    payload["destination"] = "local"
    with pytest.raises(ValidationError, match="judge receipt"):
        load(payload)


@pytest.mark.parametrize("destination", ["remote", "Cloud", "", None])
def test_destination_is_a_closed_allowlist(destination: object) -> None:
    with pytest.raises(ValidationError):
        load({**local_payload(), "destination": destination})


@pytest.mark.parametrize(
    "changes",
    [
        {"ledger_sha256": digest("foreign-ledger")},
        {"calls": []},
        {"calls": [call(KIND_AUDIT, 1), call(KIND_AUDIT, 2)]},
    ],
)
def test_receipt_that_differs_from_the_recorded_replies_is_refused(
    changes: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        load(cloud_payload(judge_receipt=planning_receipt(**changes)))


def test_reordered_or_swapped_reply_digests_are_refused() -> None:
    payload = cloud_payload(audit_response_sha256s=(digest("another-reply"),))
    with pytest.raises(ValidationError, match="differs"):
        load(payload)


def test_a_failed_negation_call_the_judgement_never_recorded_is_refused() -> None:
    # The failed call has no reply digest, so only the call count can tell the receipt holds a
    # negation call the evidence says never ran.
    audit = call(KIND_AUDIT, 1)
    audit["response_sha256"] = REPLY
    receipt = planning_receipt(calls=[call(KIND_NEGATION, 0, outcome="failed"), audit])

    with pytest.raises(ValidationError, match="differs"):
        load(cloud_payload(judge_receipt=receipt))


def test_audit_verdict_needs_an_answered_audit_call() -> None:
    entry = call(KIND_AUDIT, 1, outcome="rejected")
    entry["response_sha256"] = REPLY
    receipt = planning_receipt(calls=[entry])
    with pytest.raises(ValidationError, match="answered audit call"):
        load(cloud_payload(judge_receipt=receipt))
