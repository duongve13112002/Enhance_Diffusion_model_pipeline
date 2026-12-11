"""Decision 936: a reply refused as unbound is read again; labelled doubles, not evidence."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.model_text_contract import ReadingReceipt, RefusedReading, verify_receipt
from image_correction.model_text_reader import (
    ModelTextReadingError,
    bound_model_text_candidate,
    read_model_text_async,
)
from tests.unit.test_model_text_reader import (
    READER,
    REQUEST,
    ROSTER,
    field,
    job,
    reader,
    replay,
)


def answer(presence, outside, verdicts):
    return {
        "field_id": "F1",
        "presence": presence,
        "outside_roster": outside,
        "indexes": [{"index": n, "verdict": v} for n, v in enumerate(verdicts, 1)],
    }


def shapes():
    """The reply shapes under test, built in a function (wire vocabulary, not a source table)."""
    good = answer("absent", False, ["absent"])
    # Unbound: a self-contradictory answer (the recorded cnt-02 shape, with a listed image).
    unbound = answer("present", True, ["absent"])
    unknown = answer("absent", False, ["unknown"])
    mismatch = answer("present", False, ["affirmed"])
    invalid = answer("present", False, ["absent"])
    kinds = {"good": good, "unbound": unbound, "unknown": unknown}
    kinds |= {"mismatch": mismatch, "invalid": invalid}
    return good, unbound, unknown, mismatch, invalid, kinds


ONE = ROSTER[:1]
GOOD, UNBOUND, UNKNOWN, MISMATCH, INCONSISTENT, KINDS = shapes()


class Sequenced:
    """Call number n returns script[n] (a field-answer dict, or an exception to raise)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script[min(len(self.calls), len(self.script)) - 1]
        if isinstance(step, Exception):
            raise step
        payload = json.loads(kwargs["user_text"])
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": [step],
            }
        )
        return NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), "api-alias", READER.model_id
        )


def read(script, *, rereads, max_calls=1, roster=ONE):
    double = Sequenced(script)
    configured = reader(double, max_calls=max_calls, max_unbound_rereads=rereads)
    with job() as session:
        try:
            receipt = configured.read([field()], roster)
            error = None
        except ModelTextReadingError as caught:
            receipt, error = None, caught
    return double, configured, session, receipt, error


def test_a_refused_unbound_reply_is_read_once_more_and_the_second_reply_is_the_receipt():
    double, configured, session, receipt, error = read([UNBOUND, GOOD], rereads=1)
    assert error is None and len(double.calls) == 2 and session.spent == 2
    # The re-read is the same request: identical system text, payload and schema.
    first, second = double.calls
    assert first["user_text"] == second["user_text"]
    assert first["system_text"] == second["system_text"]
    assert first["response_schema"] == second["response_schema"]
    assert receipt.fields[0].presence == "absent" and receipt.fields[0].outside_roster is False
    assert json.loads(receipt.response_json)["fields"] == [GOOD]
    assert [json.loads(item.response_json)["fields"] for item in receipt.refused] == [[UNBOUND]]
    assert receipt.refused[0].code == "unbound"
    assert replay(receipt, [field()], ONE, configured)
    # Audit trail survives a JSON round trip of the stored lineage.
    again = ReadingReceipt.model_validate(receipt.model_dump(mode="json"))
    assert again == receipt and replay(again, [field()], ONE, configured)


def test_a_single_reply_receipt_keeps_its_bytes_without_a_refused_key():
    _, configured, _, receipt, _ = read([GOOD], rereads=1)
    assert receipt.refused == () and "refused" not in receipt.model_dump(mode="json")
    assert replay(receipt, [field()], ONE, configured)


def test_a_second_unbound_reply_behaves_as_before_and_names_both_refusals():
    double, _, session, receipt, error = read([UNBOUND, UNBOUND, GOOD], rereads=1)
    assert receipt is None and len(double.calls) == 2
    assert error.code == "model_text_reader_unbound"
    assert error.detail.startswith("field=F1 presence=present outside_roster=true")
    assert "earlier_unbound=[field=F1 presence=present outside_roster=true" in error.detail
    assert session.failure == "model_text_reader_unbound"


@pytest.mark.parametrize("first", ["unknown", "mismatch", "invalid"])
def test_no_other_refusal_is_ever_read_again(first):
    double, _, _, receipt, error = read([KINDS[first], GOOD], rereads=3)
    assert receipt is None and len(double.calls) == 1
    assert error.code.startswith("model_text_reader_") and error.code != "model_text_reader_unbound"


@pytest.mark.parametrize(
    "corrupt",
    ["not json", "{}", '{"request_sha256": "' + "0" * 64 + '"}'],
)
def test_schema_and_binding_failures_are_not_read_again(corrupt):
    calls = []

    def broken(**kwargs):
        calls.append(kwargs)
        return NegationJudgeReply(
            corrupt, hashlib.sha256(corrupt.encode()).hexdigest(), "api", READER.model_id
        )

    configured = reader(broken, max_calls=1, max_unbound_rereads=3)
    with job(), pytest.raises(ModelTextReadingError):
        configured.read([field()], ONE)
    assert len(calls) == 1


def test_a_transport_failure_is_not_a_re_read_trigger():
    double, _, _, receipt, error = read([RuntimeError("boom"), GOOD], rereads=3, max_calls=1)
    assert receipt is None and len(double.calls) == 1
    assert error.code == "model_text_reader_failed"


def test_a_transport_failure_of_the_re_read_is_reported_and_not_retried():
    double, _, session, receipt, error = read(
        [UNBOUND, RuntimeError("boom"), GOOD], rereads=1, max_calls=3
    )
    assert receipt is None and len(double.calls) == 2 and session.spent == 2
    assert error.code == "model_text_reader_failed"


def test_zero_rereads_is_the_old_single_call_behaviour():
    double, _, session, receipt, error = read([UNBOUND, GOOD], rereads=0)
    assert receipt is None and len(double.calls) == 1 and session.spent == 1
    assert error.code == "model_text_reader_unbound" and "earlier_unbound" not in error.detail


def test_the_profile_value_decides_how_many_re_reads_are_spent():
    double, _, session, receipt, _ = read([UNBOUND, UNBOUND, GOOD], rereads=2)
    assert receipt is not None and len(double.calls) == 3 and session.spent == 3
    assert len(receipt.refused) == 2
    double, _, session, receipt, error = read([UNBOUND, UNBOUND, UNBOUND, GOOD], rereads=2)
    assert receipt is None and len(double.calls) == 3 and error.code.endswith("unbound")


def test_the_re_read_allowance_is_job_wide_and_counted_in_the_calls_spent():
    double = Sequenced([UNBOUND, GOOD, UNBOUND, GOOD])
    configured = reader(double, max_calls=3, max_unbound_rereads=1)
    with job() as session:
        configured.read([field()], ONE)
        with pytest.raises(ModelTextReadingError) as caught:
            configured.read([field(path="other")], ONE)
    assert caught.value.code == "model_text_reader_unbound"
    assert session.rereads == 1 and session.spent == 3 and len(double.calls) == 3


def test_concurrent_reads_cannot_spend_more_than_the_allowance():
    attempts = []

    def unbound_then_good(**kwargs):
        payload = json.loads(kwargs["user_text"])
        seen = sum(1 for item in attempts if item == payload["fields"][0]["path"])
        attempts.append(payload["fields"][0]["path"])
        step = UNBOUND if seen == 0 else GOOD
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": [step],
            }
        )
        return NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), "api", READER.model_id
        )

    configured = reader(unbound_then_good, max_calls=2, max_unbound_rereads=1)
    with job() as session:

        def one(context, path):
            try:
                return context.run(configured.read, [field(path=path)], ONE)
            except ModelTextReadingError as error:
                return error

        # The job scope is a context variable, so each worker runs in a copy taken here.
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(one, copy_context(), path) for path in ("first", "second")]
            results = [future.result() for future in futures]
        assert session.rereads == 1
    receipts = [item for item in results if isinstance(item, ReadingReceipt)]
    errors = [item for item in results if isinstance(item, ModelTextReadingError)]
    assert len(receipts) == 1 and len(errors) == 1 and errors[0].code.endswith("unbound")
    assert session.spent == 3


@pytest.mark.asyncio
async def test_the_candidate_path_re_reads_through_the_shared_job_allowance():
    double = Sequenced([UNBOUND, GOOD])
    configured = reader(double, max_calls=1, max_unbound_rereads=1)
    with job() as session:
        with bound_model_text_candidate():
            receipt = await read_model_text_async(configured, (field(),), ONE)
        assert session.spent == 2 and len(receipt.refused) == 1
    assert json.loads(receipt.response_json)["fields"] == [GOOD]


def tamper(receipt, **changes):
    return ReadingReceipt.model_validate({**receipt.model_dump(mode="json"), **changes})


def refusal(content, code="unbound"):
    return {
        "code": code,
        "response_json": content,
        "response_sha256": hashlib.sha256(content.encode()).hexdigest(),
    }


def test_replay_accepts_only_the_accepted_reply_and_audits_real_unbound_refusals():
    _, configured, _, receipt, _ = read([UNBOUND, GOOD], rereads=1)
    keep = receipt.refused[0].model_dump(mode="json")
    # An earlier reply that would have passed is not a refusal: the receipt is void.
    good_reply = refusal(receipt.response_json)
    assert not replay(tamper(receipt, refused=[good_reply]), [field()], ONE, configured)
    # An unknown (not unbound) refusal cannot be recorded as an unbound one.
    unknown = json.loads(receipt.response_json)
    unknown["fields"] = [UNKNOWN]
    assert not replay(
        tamper(receipt, refused=[refusal(json.dumps(unknown))]), [field()], ONE, configured
    )
    # More refusals than the profile's re-read count.
    assert not replay(tamper(receipt, refused=[keep, keep]), [field()], ONE, configured)
    # A refusal that belongs to another binding, or whose hash is wrong, is void.
    other = json.loads(receipt.response_json)
    other["fields"] = [UNBOUND]
    other["binding_sha256"] = "1" * 64
    assert not replay(
        tamper(receipt, refused=[refusal(json.dumps(other))]), [field()], ONE, configured
    )
    assert not replay(
        tamper(receipt, refused=[{**keep, "response_sha256": "2" * 64}]), [field()], ONE, configured
    )
    # Swapping the accepted reply for the refused one never verifies.
    assert not replay(
        tamper(
            receipt,
            response_json=receipt.refused[0].response_json,
            response_sha256=receipt.refused[0].response_sha256,
        ),
        [field()],
        ONE,
        configured,
    )
    assert replay(receipt, [field()], ONE, configured)


def test_replay_refuses_a_receipt_with_refusals_when_the_profile_allows_none():
    _, configured, _, receipt, _ = read([UNBOUND, GOOD], rereads=1)
    strict = reader(None, max_calls=1, max_unbound_rereads=0)
    assert not verify_receipt(
        receipt,
        fields=[field()],
        roster=ONE,
        settings=strict.settings,
        reader=strict.reader,
        request_sha256=REQUEST,
        template_sha256=receipt.template_sha256,
        allow_cloud=False,
        max_envelope_bytes=strict.max_envelope_bytes,
    )
    assert replay(receipt, [field()], ONE, configured)


def test_a_refused_record_accepts_only_the_unbound_code():
    with pytest.raises(ValueError):
        RefusedReading.model_validate(refusal("{}", code="unknown"))


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.sampled_from(sorted(KINDS)), min_size=1, max_size=5),
    st.integers(min_value=0, max_value=3),
)
def test_the_retry_decision_invariant(script, rereads):
    # The double repeats its last scripted reply once the script is exhausted.
    scripted = [KINDS[item] for item in script]
    double, configured, session, receipt, error = read(scripted, rereads=rereads)
    assert len(double.calls) <= 1 + rereads
    assert session.spent == len(double.calls) and session.rereads == len(double.calls) - 1
    if receipt is not None:
        # One reply passed the strict contract and its receipt is the one replayed.
        assert replay(receipt, [field()], ONE, configured)
        assert json.loads(receipt.response_json)["fields"] == [scripted[len(double.calls) - 1]]
        assert all(
            json.loads(item.response_json)["fields"][0] == UNBOUND for item in receipt.refused
        )
        assert len(receipt.refused) == len(double.calls) - 1
    else:
        assert error.code.startswith("model_text_reader_")
        kinds = [script[min(n, len(script) - 1)] for n in range(len(double.calls))]
        # Only unbound replies are followed by another call.
        assert all(kind == "unbound" for kind in kinds[:-1])
        # The last reply was refused for good: another re-read was either spent or not allowed.
        assert kinds[-1] != "good"
        assert kinds[-1] != "unbound" or len(double.calls) == 1 + rereads
