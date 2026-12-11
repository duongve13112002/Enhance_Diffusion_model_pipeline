"""Store transfer stamping regressions with labelled Reader 2 doubles; no live semantics."""

import hashlib
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import StoreTransferReaderSettings
from image_correction.model_text_contract import (
    StoreTransferSetupError,
    require_store_reader_policy,
    store_batch_answers,
    verify_store_transfer,
)
from image_correction.model_text_reader import ModelTextReader, ModelTextReadingError
from image_correction.reader_judges import ReaderIdentity
from image_correction.references import StoreTransferProof, StoreTransferSource


class StoreReaderDouble:
    """Supplied outcomes only; this double does not decide the meaning of text."""

    def __init__(self, verdict="absent", outside=False, failure=None):
        self.verdict, self.outside, self.failure = verdict, outside, failure
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.failure:
            raise self.failure
        payload = json.loads(kwargs["user_text"])
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": [
                    {
                        "field_id": item["field_id"],
                        "presence": self.verdict,
                        "outside_roster": self.outside,
                        "indexes": [],
                    }
                    for item in payload["fields"]
                ],
            }
        )
        return NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), "test-api-alias", "test-reader"
        )


def reader(double=None, **overrides):
    values = {
        "mode": "judge",
        "provider_id": "local",
        "role": "audit",
        "require_different_model": True,
        "timeout_seconds": 4.0,
        "max_calls": 1,
        "max_envelope_bytes": 65536,
    }
    values.update(overrides)
    settings = StoreTransferReaderSettings.model_validate(values)
    from image_correction.config import ImageReaderSettings

    return ModelTextReader(
        ImageReaderSettings.model_validate(
            {**settings.model_dump(exclude={"max_envelope_bytes"}), "max_unbound_rereads": 0}
        ),
        ReaderIdentity("local", "test-reader"),
        double or StoreReaderDouble(),
        settings.max_envelope_bytes,
    )


def source(text="material", *, record_id="transfer-a", payload="a" * 64, role="allowed"):
    return StoreTransferSource(
        record_id=record_id,
        payload_sha256=payload,
        transfer_role=role,
        phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
    )


def stamp(configured, items):
    return configured.stamp_store(
        items,
        allow_cloud=False,
        owner_run_id="test-index-build",
        remaining_seconds=lambda: 30.0,
        cancelled=lambda: False,
    )


def proof_for(configured=None, text="material", **source_overrides):
    configured = configured or reader()
    origin = source(text, **source_overrides)
    proof = StoreTransferProof(
        record_id=origin.record_id,
        payload_sha256=origin.payload_sha256,
        batches=stamp(configured, [(origin, text)]),
    )
    return configured, proof


def test_store_writer_is_record_and_phrase_replay_refuses():
    configured, proof = proof_for()
    policy = configured.store_policy(allow_cloud=False)
    assert verify_store_transfer(proof, "material", "allowed", policy)
    assert not verify_store_transfer(proof, "material!", "allowed", policy)
    assert not verify_store_transfer(proof, "material", "prohibited", policy)
    for change in ({"record_id": "other"}, {"payload_sha256": "b" * 64}):
        changed = StoreTransferProof.model_validate({**proof.model_dump(), **change})
        assert not verify_store_transfer(changed, "material", "allowed", policy)
    assert "writer_model_id" not in proof.model_dump_json()


@pytest.mark.parametrize(
    "change",
    [
        {"reader_model_id": "other"},
        {"provider_id": "other"},
        {"role": "planner"},
        {"template_sha256": "b" * 64},
        {"timeout_seconds": 9.0},
        {"max_calls": 2},
        {"max_envelope_bytes": 99999},
        {"require_different_model": False},
        {"allow_cloud": True},
    ],
)
def test_changed_reader_policy_refuses_offline_and_at_load(change):
    configured, proof = proof_for()
    policy = configured.store_policy(allow_cloud=False)
    changed = type(policy).model_validate({**policy.model_dump(), **change})
    assert not verify_store_transfer(proof, "material", "allowed", changed)
    with pytest.raises(StoreTransferSetupError, match="re-stamp"):
        require_store_reader_policy(policy, changed, has_phrases=True)


@pytest.mark.parametrize("actual,expected", [(None, None), (None, "current"), ("current", None)])
def test_curator_store_without_matching_stamp_policy_is_loud_setup_error(actual, expected):
    policy = reader().store_policy(allow_cloud=False)
    with pytest.raises(StoreTransferSetupError):
        require_store_reader_policy(
            policy if actual else None, policy if expected else None, has_phrases=True
        )


@pytest.mark.parametrize(
    "verdict,outside", [("present", True), ("unknown", None), ("absent", None)]
)
def test_completed_refusal_is_recorded_and_never_admitted(verdict, outside):
    configured, proof = proof_for(reader(StoreReaderDouble(verdict, outside)))
    assert len(proof.batches) == 1
    assert not verify_store_transfer(
        proof, "material", "allowed", configured.store_policy(allow_cloud=False)
    )


def test_deduplicated_phrases_across_records_use_one_batch_and_no_runtime_calls():
    double = StoreReaderDouble()
    configured = reader(double, max_envelope_bytes=262144)
    items = [
        (source(text, record_id=f"transfer-{index}"), text)
        for index in range(100)
        for text in ("material", "geometry", "color")
    ]
    batches = stamp(configured, items)
    assert len(double.calls) == 1
    assert len(json.loads(double.calls[0]["user_text"])["fields"]) == 3
    for origin, text in items:
        proof = StoreTransferProof(
            record_id=origin.record_id, payload_sha256=origin.payload_sha256, batches=batches
        )
        assert verify_store_transfer(
            proof, text, "allowed", configured.store_policy(allow_cloud=False)
        )
    assert len(double.calls) == 1


def test_budget_exhaustion_is_named_and_makes_no_partial_calls():
    double = StoreReaderDouble()
    configured = reader(double, max_envelope_bytes=1400)
    items = [(source("x" * 100 + str(index)), "x" * 100 + str(index)) for index in range(8)]
    with pytest.raises(ModelTextReadingError, match=r"max_calls|envelope"):
        stamp(configured, items)
    assert double.calls == []


def test_transport_failure_is_not_retried():
    double = StoreReaderDouble(failure=OSError("labelled interruption"))
    configured = reader(double, max_calls=3)
    with pytest.raises(OSError):
        stamp(configured, [(source(), "material")])
    assert len(double.calls) == 1


@pytest.mark.parametrize("text", ["zero\u200bwidth", "surrogate\ud800"])
def test_invisible_or_invalid_phrase_is_structurally_refused(text):
    configured = reader()
    if "\ud800" in text:
        with pytest.raises(UnicodeError):
            source(text)
    else:
        with pytest.raises(ModelTextReadingError, match="phrase_invalid"):
            stamp(configured, [(source(text), text)])


def test_unnormalized_and_compatibility_phrase_bytes_require_their_own_receipts():
    for text, other in [("e\u0301", "é"), ("\uff4daterial", "material")]:
        configured, proof = proof_for(text=text)
        policy = configured.store_policy(allow_cloud=False)
        assert verify_store_transfer(proof, text, "allowed", policy)
        assert not verify_store_transfer(proof, other, "allowed", policy)


@pytest.mark.parametrize(
    "key",
    [
        "mode",
        "provider_id",
        "role",
        "require_different_model",
        "timeout_seconds",
        "max_calls",
        "max_envelope_bytes",
    ],
)
def test_every_store_reader_setting_is_required(key):
    configured = reader()
    values = {
        **configured.settings.model_dump(),
        "max_envelope_bytes": configured.max_envelope_bytes,
    }
    del values[key]
    with pytest.raises(ValidationError):
        StoreTransferReaderSettings.model_validate(values)


def test_complete_response_coverage_cannot_be_forged():
    _, proof = proof_for()
    batch = proof.batches[0]
    reply = json.loads(batch.response_json)
    reply["fields"] = []
    content = json.dumps(reply)
    altered = type(batch).model_validate(
        {
            **batch.model_dump(),
            "response_json": content,
            "response_sha256": hashlib.sha256(content.encode()).hexdigest(),
        }
    )
    with pytest.raises(ValueError, match=r"coverage|ordered"):
        store_batch_answers(altered)


@given(
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs", "Cc", "Cf")), min_size=1, max_size=30
    )
)
def test_property_bound_phrase_bytes_cannot_be_replayed_after_change(text):
    from image_correction.auto_reference_safety import transfer_text_is_safe

    if not transfer_text_is_safe(text):
        return
    configured, proof = proof_for(text=text)
    policy = configured.store_policy(allow_cloud=False)
    assert verify_store_transfer(proof, text, "allowed", policy)
    assert not verify_store_transfer(proof, text + "x", "allowed", policy)


def test_nondefault_call_budget_enables_multiple_complete_batches():
    items = [(source("a" * 70 + str(index)), "a" * 70 + str(index)) for index in range(30)]
    double = StoreReaderDouble()
    configured = reader(double, max_calls=30, max_envelope_bytes=4000)
    batches = stamp(configured, items)
    assert 1 < len(batches) == len(double.calls) <= 30
    with pytest.raises(ModelTextReadingError, match="max_calls"):
        stamp(reader(max_envelope_bytes=4000), items)


@pytest.mark.parametrize("remaining,cancelled", [(0.0, False), (30.0, True)])
def test_expired_or_cancelled_stamp_never_calls_reader(remaining, cancelled):
    double = StoreReaderDouble()
    configured = reader(double)
    with pytest.raises(ModelTextReadingError, match="deadline"):
        configured.stamp_store(
            [(source(), "material")],
            allow_cloud=False,
            owner_run_id="synthetic-store-build",
            remaining_seconds=lambda: remaining,
            cancelled=lambda: cancelled,
        )
    assert double.calls == []


def test_changed_contract_version_is_not_an_allowlist_receipt():
    configured, proof = proof_for()
    batch = proof.batches[0].model_copy(update={"contract_version": "future-contract"})
    forged = proof.model_copy(update={"batches": (batch,)})
    assert not verify_store_transfer(
        forged, "material", "allowed", configured.store_policy(allow_cloud=False)
    )


@given(
    st.sampled_from(["record", "payload", "role", "model", "template", "contract"]),
    st.text(alphabet=st.characters(categories=("L", "M", "N")), min_size=1, max_size=20),
)
def test_property_every_bound_identity_component_is_required(component, text):
    configured, proof = proof_for(text=text)
    policy = configured.store_policy(allow_cloud=False)
    role = "allowed"
    assert verify_store_transfer(proof, text, role, policy)
    if component == "record":
        proof = proof.model_copy(update={"record_id": "other-record"})
    elif component == "payload":
        proof = proof.model_copy(update={"payload_sha256": "b" * 64})
    elif component == "role":
        role = "prohibited"
    elif component == "model":
        policy = policy.model_copy(update={"reader_model_id": "other-model"})
    elif component == "template":
        policy = policy.model_copy(update={"template_sha256": "b" * 64})
    else:
        proof = proof.model_copy(
            update={
                "batches": (
                    proof.batches[0].model_copy(update={"contract_version": "other-contract"}),
                )
            }
        )
    assert not verify_store_transfer(proof, text, role, policy)


def test_same_phrase_across_allowed_and_prohibited_records_is_read_once():
    double = StoreReaderDouble()
    configured = reader(double)
    items = [
        (source(record_id="allowed-record"), "material"),
        (source(record_id="prohibited-record", role="prohibited"), "material"),
    ]
    batches = stamp(configured, items)
    assert len(double.calls) == len(batches[0].phrase_sha256) == 1
    for origin, text in items:
        proof = StoreTransferProof(
            record_id=origin.record_id, payload_sha256=origin.payload_sha256, batches=batches
        )
        assert verify_store_transfer(
            proof, text, origin.transfer_role, configured.store_policy(allow_cloud=False)
        )
