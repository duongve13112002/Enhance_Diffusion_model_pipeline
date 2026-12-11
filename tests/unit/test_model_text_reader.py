"""Attempt-1 PM pre-mortem regressions: labelled reading doubles, never semantic/live proof."""

import asyncio
import hashlib
import json
import sys
import threading
import unicodedata
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import ImageReaderSettings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH
from image_correction.model_text_contract import ModelTextField, verify_receipt
from image_correction.model_text_reader import (
    MODEL_TEXT_TEMPLATE_SHA256,
    ModelTextReader,
    ModelTextReadingError,
    bound_model_text_job,
    current_model_text_session,
    invalidate_model_text_job,
    read_model_text_async,
    require_model_text_promotions_active,
)
from image_correction.reader_judges import ReaderIdentity

WRITER = ReaderIdentity("local", "writer-model")
READER = ReaderIdentity("local", "reader-model")
REQUEST = hashlib.sha256(b"original user request").hexdigest()
ROSTER = ("a" * 64, "b" * 64)


def field(text="a synthetic subject", path="candidate", indexes=(), writer=WRITER):
    return ModelTextField(path, text, writer, indexes)


class ScriptedReader:
    """Answers are supplied test labels; this double does not understand text."""

    def __init__(self, answers=None, corrupt=None):
        self.answers = answers
        self.corrupt = corrupt
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        payload = json.loads(kwargs["user_text"])
        answers = self.answers
        if answers is None:
            answers = [
                {
                    "field_id": item["field_id"],
                    "presence": "absent",
                    "outside_roster": False,
                    "indexes": [
                        {"index": index, "verdict": "absent"} for index in item["image_indexes"]
                    ],
                }
                for item in payload["fields"]
            ]
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": answers,
            }
        )
        if self.corrupt:
            content = self.corrupt(content)
        return NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), "api-alias", READER.model_id
        )


def reader(double, **overrides):
    settings = ImageReaderSettings.model_validate(
        {
            "mode": "judge",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": True,
            "timeout_seconds": 3.5,
            "max_calls": 3,
            # 0 keeps the pre-936 single call for the older tests; re-read tests override it.
            "max_unbound_rereads": 0,
            **overrides,
        }
    )
    return ModelTextReader(settings, READER, double, 65536)


@contextmanager
def job(*, remaining=lambda: 8.0, cancelled=lambda: False, replay=False):
    with bound_model_text_job(
        request_id="job",
        request_sha256=REQUEST,
        allow_cloud=False,
        cancelled=cancelled,
        remaining_seconds=remaining,
        replay=replay,
    ) as session:
        yield session


def replay(receipt, fields, roster, configured):
    return verify_receipt(
        receipt,
        fields=fields,
        roster=roster,
        settings=configured.settings,
        reader=configured.reader,
        request_sha256=REQUEST,
        template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
        allow_cloud=False,
        max_envelope_bytes=configured.max_envelope_bytes,
    )


def test_independence_checks_every_actual_contributor_not_only_the_audit_publisher():
    scripted = ScriptedReader()
    composite = replace(field(), additional_writers=(READER,))
    with job(), pytest.raises(ModelTextReadingError):
        reader(scripted).read((composite,), ())
    assert scripted.calls == []
    with job():
        receipt = reader(scripted, require_different_model=False).read((composite,), ())
    assert receipt.relations == ("same_model",)


@pytest.mark.asyncio
async def test_async_cancellation_joins_the_owned_reader_and_revokes_the_job():
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()
    scripted = ScriptedReader()

    def blocking(**kwargs):
        entered.set()
        try:
            assert release.wait(2.0), "test reader release was not signalled"
            return scripted(**kwargs)
        finally:
            closed.set()

    with job() as session:
        task = asyncio.create_task(read_model_text_async(reader(blocking), (field(),), ()))
        try:
            async with asyncio.timeout(1.0):
                while not entered.is_set():
                    await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not closed.is_set()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert closed.is_set()
        assert session.failure == "model_text_reader_cancelled"
        with pytest.raises(ModelTextReadingError):
            require_model_text_promotions_active()


@pytest.mark.asyncio
async def test_concurrent_fields_share_one_cap_and_a_failed_batch_revokes_all_results():
    entered, release = threading.Event(), threading.Event()
    scripted = ScriptedReader()

    def blocking(**kwargs):
        entered.set()
        assert release.wait(2.0), "test reader release was not signalled"
        return scripted(**kwargs)

    configured = reader(blocking, max_calls=1)
    with job() as session:
        first = asyncio.create_task(read_model_text_async(configured, (field(),), ()))
        try:
            async with asyncio.timeout(1.0):
                while not entered.is_set():
                    await asyncio.sleep(0)
            with pytest.raises(ModelTextReadingError, match="calls_exhausted"):
                await read_model_text_async(configured, (field(path="another"),), ())
        finally:
            release.set()
            with pytest.raises(ModelTextReadingError):
                await first
        assert session.spent == 1 and len(scripted.calls) == 1


@pytest.mark.parametrize(
    "text",
    [
        "as in the second picture",
        "ikinci resimdeki gibi",
        "jak na drugim obrazie",
        "第二張圖一樣",
        "مثل الصورة الثانية",
        "ภาพที่สอง",
        "use all images except the last one",
        "ikinci resimdeki như 第二張圖, sans la dernière الصورة",
    ],
)
def test_words_ranges_exceptions_and_empty_writer_declaration_require_reader_clearance(text):
    # PM 1/5/25: every script follows the same call; the supplied reader label catches omission.
    double = ScriptedReader(
        [{"field_id": "F1", "presence": "present", "outside_roster": True, "indexes": []}]
    )
    with job(), pytest.raises(ModelTextReadingError):
        reader(double).read([field(text)], ())
    assert len(double.calls) == 1


@pytest.mark.parametrize("text", ["image\u200b2", "image\u200c2", "image\u20602", "image\ufeff2"])
def test_invisible_characters_refuse_before_reader_call(text):
    double = ScriptedReader()
    with job(), pytest.raises(ModelTextReadingError):
        reader(double).read([field(text)], ROSTER)
    assert double.calls == []


@pytest.mark.parametrize("text", ["the \uff12 picture", "الصورة ٢", "चित्र २", "the ② picture"])
def test_digit_scripts_have_one_normalized_view_but_exact_raw_byte_binding(text):
    double = ScriptedReader()
    configured = reader(double)
    fields = [field(text)]
    with job():
        receipt = configured.read(fields, ())
    assert json.loads(double.calls[0]["user_text"])["fields"][0]["text"] == unicodedata.normalize(
        "NFKC", text
    )
    assert replay(receipt, fields, (), configured)
    assert not replay(receipt, [field(text + " ")], (), configured)
    normalized = unicodedata.normalize("NFKC", text)
    if normalized != text:
        assert not replay(receipt, [field(normalized)], (), configured)


def test_negated_mention_is_present_and_cannot_match_an_empty_writer_set():
    answers = [
        {
            "field_id": "F1",
            "presence": "present",
            "outside_roster": False,
            "indexes": [{"index": 1, "verdict": "absent"}, {"index": 2, "verdict": "negated"}],
        }
    ]
    double = ScriptedReader(answers)
    with job(), pytest.raises(ModelTextReadingError):
        reader(double).read([field("not image two")], ROSTER)
    with job():
        receipt = reader(ScriptedReader(answers)).read(
            [field("not image two", indexes=(2,))], ROSTER
        )
    assert receipt.fields[0].presence == "present"
    assert receipt.fields[0].indexes[1].verdict == "negated"


def test_quoted_rendered_label_can_be_absent_as_decided_by_reader():
    double = ScriptedReader()
    with job():
        receipt = reader(double).read([field('print "image 2" on the door')], ROSTER)
    assert receipt.fields[0].presence == "absent"
    assert (
        json.loads(double.calls[0]["user_text"])["fields"][0]["text"]
        == 'print "image 2" on the door'
    )


def test_quoted_reference_is_not_stripped_or_treated_as_a_rendered_label():
    text = 'use the subject from "image 2"'
    scripted = ScriptedReader(
        [
            {
                "field_id": "F1",
                "presence": "present",
                "outside_roster": False,
                "indexes": [
                    {"index": 1, "verdict": "absent"},
                    {"index": 2, "verdict": "affirmed"},
                ],
            }
        ]
    )
    with job(), pytest.raises(ModelTextReadingError, match="mismatch"):
        reader(scripted).read([field(text)], ROSTER)
    assert json.loads(scripted.calls[0]["user_text"])["fields"][0]["text"] == text


@pytest.mark.parametrize("change", ["order", "paths", "texts"])
def test_receipt_cannot_be_transposed_between_two_fields(change):
    configured = reader(ScriptedReader())
    fields = [
        field("first", path="requirements[0].text"),
        field("second", path="edits[0].subject"),
    ]
    with job():
        receipt = configured.read(fields, ROSTER)
    assert replay(receipt, fields, ROSTER, configured)
    if change == "order":
        changed = list(reversed(fields))
    else:
        key = "path" if change == "paths" else "text"
        changed = [
            replace(item, **{key: getattr(other, key)})
            for item, other in zip(fields, reversed(fields), strict=True)
        ]
    assert not replay(receipt, changed, ROSTER, configured)


def test_zero_attachments_still_asks_whole_text_presence():
    double = ScriptedReader()
    with job():
        receipt = reader(double).read([field()], ())
    assert len(double.calls) == 1 and receipt.fields[0].presence == "absent"
    assert json.loads(double.calls[0]["user_text"])["fields"][0]["image_indexes"] == []


@pytest.mark.parametrize("mode", ["off", "unavailable", "unbound"])
def test_off_unavailable_or_unbound_reader_never_grants_authority(mode):
    double = ScriptedReader()
    configured = reader(double, mode="off") if mode == "off" else reader(double)
    if mode == "unavailable":
        configured = replace(configured, judge=None)
    if mode == "unbound":
        with pytest.raises(ModelTextReadingError, match="job_unbound"):
            configured.read([field()], ())
    else:
        with job(), pytest.raises(ModelTextReadingError, match="unavailable"):
            configured.read([field()], ())
    assert not double.calls


def test_actual_writer_identity_controls_independence_and_same_model_evidence():
    double = ScriptedReader()
    with job(), pytest.raises(ModelTextReadingError):
        reader(double).read([field(writer=READER)], ())
    assert not double.calls
    with job():
        receipt = reader(double, require_different_model=False).read([field(writer=READER)], ())
    assert receipt.relations == ("same_model",)


def test_shared_job_cap_survives_fields_stages_and_nested_repair_context():
    double = ScriptedReader()
    configured = reader(double, max_calls=2)
    with job() as session:
        configured.read([field(path="first"), field(path="second")], ())
        with job():
            configured.read([field(path="repaired")], ())
        assert session.spent == 2
        with pytest.raises(ModelTextReadingError, match="exhausted"):
            configured.read([field(path="later-stage")], ())
        assert session.failure is not None
        with pytest.raises(ModelTextReadingError), job():
            pass
    assert len(double.calls) == 2


def test_transport_retry_spends_shared_cap_without_resetting_for_next_field():
    scripted = ScriptedReader()
    calls = []

    def transport(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("labelled transient transport failure")
        return scripted(**kwargs)

    configured = reader(transport, max_calls=2)
    with job() as session:
        configured.read([field()], ())
        assert session.spent == 2
        assert calls[1]["timeout_seconds"] <= calls[0]["timeout_seconds"]
        with pytest.raises(ModelTextReadingError, match="calls_exhausted"):
            configured.read([field(path="later")], ())
    assert len(calls) == 2


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda text: text[:-1],
        lambda text: text.replace('"F1"', '"foreign"'),
        lambda text: text.replace('"absent"', '"unknown"'),
        lambda text: '{"request_sha256":"x","request_sha256":"y"}',
        lambda text: "[" * 65 + "0" + "]" * 65,
    ],
)
def test_malformed_truncated_duplicate_unknown_or_foreign_reply_refuses_entire_batch(corrupt):
    with job() as session, pytest.raises(ModelTextReadingError):
        reader(ScriptedReader(corrupt=corrupt)).read(
            [field(path="first"), field(path="second")], ROSTER
        )
    assert session.failure is not None


@pytest.mark.parametrize("change", ["missing", "duplicate", "extra", "duplicate-index"])
def test_complete_ordered_question_coverage_is_required(change):
    indexes = [{"index": 1, "verdict": "absent"}, {"index": 2, "verdict": "absent"}]
    answer = {"field_id": "F1", "presence": "absent", "outside_roster": False, "indexes": indexes}
    answers = [answer]
    if change == "missing":
        answers = []
    elif change == "duplicate":
        answers = [answer, answer]
    elif change == "extra":
        answers = [answer, {**answer, "field_id": "F2"}]
    else:
        answer["indexes"] = [indexes[0], indexes[0]]
    with job(), pytest.raises(ModelTextReadingError):
        reader(ScriptedReader(answers)).read([field()], ROSTER)


def test_failed_preflight_batch_revokes_promotions_even_before_a_call_is_spent():
    configured = replace(reader(ScriptedReader()), max_envelope_bytes=2048)
    with job() as session:
        with pytest.raises(ModelTextReadingError, match="payload_oversized"):
            configured.read([field("x" * 3000)], ())
        assert session.spent == 0
        # The first stored failure is reported, never the constant inactive code.
        with pytest.raises(ModelTextReadingError, match="payload_oversized"):
            require_model_text_promotions_active()


@pytest.mark.parametrize("mutation", ["canonical-model", "response-hash"])
def test_reader_reply_requires_actual_model_identity_and_exact_response_hash(mutation):
    scripted = ScriptedReader()

    def malformed(**kwargs):
        reply = scripted(**kwargs)
        return replace(
            reply,
            **(
                {"model_identity": "foreign"}
                if mutation == "canonical-model"
                else {"sha256": "0" * 64}
            ),
        )

    with job(), pytest.raises(ModelTextReadingError, match="reply_unbound"):
        reader(malformed).read([field()], ROSTER)


def test_durable_replay_checks_the_stored_response_hash():
    configured = reader(ScriptedReader())
    fields = [field()]
    with job():
        receipt = configured.read(fields, ROSTER)
    corrupt = receipt.model_copy(update={"response_sha256": "0" * 64})
    assert not replay(corrupt, fields, ROSTER, configured)


def test_oversized_payload_refuses_without_truncation_or_call():
    double = ScriptedReader()
    configured = replace(reader(double), max_envelope_bytes=2048)
    with job(), pytest.raises(ModelTextReadingError, match="payload_oversized"):
        configured.read([field("x" * 3000)], ())
    assert not double.calls


def test_oversized_response_refuses_without_parsing_a_truncated_prefix():
    scripted = ScriptedReader(corrupt=lambda text: text + " " * 65536)
    with job() as session, pytest.raises(ModelTextReadingError, match="reply_oversized"):
        reader(scripted).read([field()], ())
    assert session.failure == "model_text_reader_reply_oversized"
    assert len(scripted.calls) == 1


@pytest.mark.parametrize("deadline", ["batch", "job"])
def test_post_reply_deadline_revokes_earlier_fields_without_another_call(monkeypatch, deadline):
    import image_correction.model_text_reader as module

    clock = {"now": 100.0, "remaining": 8.0}
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    scripted = ScriptedReader()

    def expires(**kwargs):
        reply = scripted(**kwargs)
        if len(scripted.calls) == 2:
            if deadline == "batch":
                clock["now"] = 104.0
            else:
                clock["remaining"] = 0.0
        return reply

    configured = reader(expires)
    with job(remaining=lambda: clock["remaining"]) as session:
        configured.read([field(path="earlier")], ())
        with pytest.raises(ModelTextReadingError, match="deadline"):
            configured.read([field(path="later"), field(path="last")], ())
        assert session.failure == "model_text_reader_deadline"
        with pytest.raises(ModelTextReadingError):
            require_model_text_promotions_active()
    assert len(scripted.calls) == 2


def test_cancel_after_reply_and_exhausted_deadline_grant_no_partial_authority():
    state = {"cancelled": False}
    double = ScriptedReader(corrupt=lambda text: (state.update(cancelled=True), text)[1])
    with job(cancelled=lambda: state["cancelled"]) as session, pytest.raises(ModelTextReadingError):
        reader(double).read([field(path="one"), field(path="two")], ())
    assert session.failure is not None
    never = ScriptedReader()
    with job(remaining=lambda: 0.0), pytest.raises(ModelTextReadingError):
        reader(never).read([field()], ())
    assert not never.calls


def test_durable_replay_uses_only_hashes_and_replay_session_makes_zero_calls():
    double = ScriptedReader()
    configured = reader(double)
    fields = [field()]
    with job():
        receipt = configured.read(fields, ROSTER)
    assert replay(receipt, fields, ROSTER, configured)
    assert len(double.calls) == 1
    with job(replay=True), pytest.raises(ModelTextReadingError, match="replay_refused"):
        configured.read(fields, ROSTER)
    assert len(double.calls) == 1
    with pytest.raises(ModelTextReadingError, match="unbound"):
        current_model_text_session()


@given(
    st.sampled_from(
        ["text", "path", "writer", "roster", "settings", "template", "request", "cloud", "envelope"]
    ),
    st.text(min_size=1, max_size=20),
)
def test_any_binding_corruption_never_grants_authority(part, suffix):
    double = ScriptedReader()
    configured = reader(double)
    fields = [field()]
    with job():
        receipt = configured.read(fields, ROSTER)
    kwargs = {
        "fields": fields,
        "roster": ROSTER,
        "settings": configured.settings,
        "reader": configured.reader,
        "request_sha256": REQUEST,
        "template_sha256": MODEL_TEXT_TEMPLATE_SHA256,
        "allow_cloud": False,
        "max_envelope_bytes": configured.max_envelope_bytes,
    }
    if part in {"text", "path"}:
        original = fields[0]
        kwargs["fields"] = [replace(original, **{part: getattr(original, part) + suffix})]
    elif part == "writer":
        kwargs["fields"] = [
            replace(fields[0], writer=ReaderIdentity("local", "other-model" + suffix))
        ]
    elif part == "roster":
        kwargs["roster"] = tuple(reversed(ROSTER))
    elif part == "settings":
        kwargs["settings"] = configured.settings.model_copy(update={"max_calls": 4})
    elif part == "cloud":
        kwargs["allow_cloud"] = True
    elif part == "envelope":
        kwargs["max_envelope_bytes"] = configured.max_envelope_bytes + 1
    else:
        kwargs["template_sha256" if part == "template" else "request_sha256"] = "0" * 64
    assert not verify_receipt(receipt, **kwargs)


FIRST_CODES = [
    "model_text_reader_failed",
    "model_text_reader_binding_invalid",
    "model_text_reader_reply_invalid",
    "model_text_reader_deadline",
    "model_text_reader_cancelled",
    "model_text_reader_job_binding_changed",
]


@pytest.mark.parametrize("code", FIRST_CODES)
def test_every_later_stage_reports_the_first_stored_failure_not_the_constant(code):
    with job() as session:
        session.invalidate(code, "RuntimeError")
        session.invalidate("model_text_reader_later_cause", "KeyError")
        for gate in (require_model_text_promotions_active, session.require_active):
            with pytest.raises(ModelTextReadingError) as caught:
                gate()
            assert (caught.value.code, caught.value.detail) == (code, "RuntimeError")
        with pytest.raises(ModelTextReadingError) as caught:
            current_model_text_session()
        assert caught.value.code == code


def test_reused_job_scope_reports_the_first_failure_for_edit_and_generate_then_edit():
    # The edit and generate-then-edit stages reuse the bound job scope by request id.
    with job() as session:
        session.invalidate("model_text_reader_failed", "ValueError")
        with pytest.raises(ModelTextReadingError) as caught, job():
            pass
        assert (caught.value.code, caught.value.detail) == (
            "model_text_reader_failed",
            "ValueError",
        )


def test_binding_change_and_cancellation_keep_their_own_codes():
    with job() as session:
        with (
            pytest.raises(ModelTextReadingError, match="job_binding_changed"),
            bound_model_text_job(
                request_id="job",
                request_sha256="0" * 64,
                allow_cloud=False,
                cancelled=lambda: False,
                remaining_seconds=lambda: 8.0,
                replay=False,
            ),
        ):
            pass
        assert session.failure == "model_text_reader_job_binding_changed"
    with job() as session:
        invalidate_model_text_job("model_text_reader_cancelled")
        with pytest.raises(ModelTextReadingError, match="cancelled"):
            session.require_active()


def test_constant_inactive_code_is_only_for_closed_or_cancelled_without_a_failure():
    with job(cancelled=lambda: True) as session:
        assert session.failure is None
        with pytest.raises(ModelTextReadingError, match=r"^model_text_reader_inactive$"):
            session.require_active()
    with job() as session:
        pass
    assert session.failure is None
    with pytest.raises(ModelTextReadingError, match=r"^model_text_reader_inactive$"):
        session.require_active()


@given(st.lists(st.text(min_size=1, max_size=12), min_size=1, max_size=6))
def test_first_failure_wins_over_any_later_invalidations(codes):
    with job() as session:
        for index, code in enumerate(codes):
            session.invalidate(code, f"d{index}")
        with pytest.raises(ModelTextReadingError) as caught:
            session.require_active()
        assert (caught.value.code, caught.value.detail) == (codes[0], "d0")


def test_inconsistent_reply_is_a_reply_invalid_refusal_with_the_presence_check():
    marker = "SECRET-FIELD-MARKER"
    answers = [{"field_id": "F1", "presence": "present", "outside_roster": False, "indexes": []}]
    # The reply is schema-valid but whole-text presence and per-image reading disagree.
    answers[0]["indexes"] = [{"index": 1, "verdict": "absent"}, {"index": 2, "verdict": "absent"}]
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader(answers)).read([field(marker)], ROSTER)
    error = caught.value
    assert error.code == "model_text_reader_reply_invalid"
    assert error.detail == "fields.0.presence_consistency"
    assert marker not in str(error) and marker not in str(error.detail)
    assert (session.failure, session.failure_detail) == (error.code, error.detail)


@pytest.mark.parametrize(
    ("corrupt", "detail"),
    [
        (lambda text: text[:-1], "json.syntax"),
        (
            lambda text: '{"PRIVATE-REPLY-MARKER": "x", "PRIVATE-REPLY-MARKER": "y"}',
            "json.duplicate_key",
        ),
        (lambda text: '{"token": NaN}', "json.nonfinite_number"),
        (lambda text: "[" * (MAX_STORED_JSON_DEPTH + 1), "json.depth"),
        (lambda text: text.replace('"F1"', '"PRIVATE-REPLY-MARKER"'), "fields.field_id_order"),
        (
            lambda text: text.replace('"index": 2', '"index": 1'),
            "fields.0.indexes_order",
        ),
        (
            lambda text: text.replace(
                '"verdict": "absent"', '"verdict": "PRIVATE-REPLY-MARKER"', 1
            ),
            "schema.fields.0.indexes.0.verdict",
        ),
        (
            lambda text: text.replace(
                '"field_id": "F1"', '"PRIVATE-REPLY-MARKER": 1, "field_id": "F1"'
            ),
            "schema.fields.0.extra_field",
        ),
    ],
)
def test_unparseable_or_incomplete_reply_identifies_the_failed_check(corrupt, detail):
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader(corrupt=corrupt)).read([field("PRIVATE-SOURCE-MARKER")], ROSTER)
    assert caught.value.code == session.failure == "model_text_reader_reply_invalid"
    assert caught.value.detail == session.failure_detail == detail
    assert "PRIVATE-" not in str(caught.value)


def test_reply_with_invalid_unicode_reports_utf8_check():
    def malformed(**kwargs):
        reply = ScriptedReader()(**kwargs)
        return replace(reply, content="\ud800")

    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(malformed).read([field()], ROSTER)
    assert caught.value.code == "model_text_reader_reply_invalid"
    assert caught.value.detail == "reply.utf8"


def test_reply_with_out_of_range_json_integer_reports_value_check():
    digit_limit = sys.get_int_max_str_digits()
    if not digit_limit:
        pytest.skip("the interpreter has no decimal conversion limit")
    oversized = "1" * (digit_limit + 1)
    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader(corrupt=lambda _: '{"number":' + oversized + "}")).read(
            [field()], ROSTER
        )
    assert caught.value.code == "model_text_reader_reply_invalid"
    assert caught.value.detail == "json.value"


def test_binding_refusal_is_binding_invalid_and_spends_no_call():
    double = ScriptedReader()
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(double).read([field("image\u200b2")], ROSTER)
    assert caught.value.code == session.failure == "model_text_reader_binding_invalid"
    assert double.calls == [] and session.spent == 0


def test_unexpected_exception_keeps_only_its_class_name():
    def boom(**kwargs):
        raise RuntimeError("PAYLOAD-TEXT-MUST-NOT-LEAK")

    with job() as session:
        with pytest.raises(ModelTextReadingError) as caught:
            reader(boom, max_calls=1).read([field()], ROSTER)
        error = caught.value
        assert (error.code, error.detail) == ("model_text_reader_failed", "RuntimeError")
        assert "PAYLOAD-TEXT" not in str(error) and error.__cause__ is None
        assert (session.failure, session.failure_detail) == (error.code, "RuntimeError")
        with pytest.raises(ModelTextReadingError) as later:
            require_model_text_promotions_active()
        assert (later.value.code, later.value.detail) == (
            "model_text_reader_failed",
            "RuntimeError",
        )


def test_judge_errors_and_answer_refusals_keep_their_existing_codes():
    from image_correction.auto_reference_negation_judge import NegationJudgeError

    def failing(**kwargs):
        raise NegationJudgeError("timeout")

    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(failing, max_calls=1).read([field()], ROSTER)
    assert (caught.value.code, caught.value.detail) == ("vlm_timeout", None)
    assert session.failure == "vlm_timeout"
    answers = [
        {
            "field_id": "F1",
            "presence": "present",
            "outside_roster": False,
            "indexes": [{"index": 1, "verdict": "affirmed"}, {"index": 2, "verdict": "absent"}],
        }
    ]
    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader(answers)).read([field()], ROSTER)
    assert caught.value.code == "model_text_reader_mismatch"
    assert caught.value.confirmed == (1,) and caught.value.detail is None


@pytest.mark.parametrize("state", ["cancelled", "closed"])
def test_a_stored_failure_wins_over_a_cancelled_or_closed_scope(state):
    cancelled = {"now": False}
    with job(cancelled=lambda: cancelled["now"]) as session:
        session.invalidate("model_text_reader_failed", "RuntimeError")
        if state == "cancelled":
            cancelled["now"] = True
        else:
            session.closed = True
        with pytest.raises(ModelTextReadingError) as caught:
            session.require_active()
        assert (caught.value.code, caught.value.detail) == (
            "model_text_reader_failed",
            "RuntimeError",
        )


@pytest.mark.parametrize("phase", ["binding", "reply"])
def test_a_non_value_error_in_binding_or_reply_stays_the_generic_failure(phase, monkeypatch):
    import image_correction.model_text_reader as module

    def boom(*args, **kwargs):
        raise TypeError("PAYLOAD-TEXT-MUST-NOT-LEAK")

    monkeypatch.setattr(module, "binding_payload" if phase == "binding" else "parse_reply", boom)
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader()).read([field()], ROSTER)
    assert (caught.value.code, caught.value.detail) == ("model_text_reader_failed", "TypeError")
    assert "PAYLOAD-TEXT" not in str(caught.value)
    assert (session.failure, session.failure_detail) == ("model_text_reader_failed", "TypeError")


def test_failure_and_detail_come_from_one_stored_pair():
    with job() as session:
        assert (session.failure, session.failure_detail) == (None, None)
        session.invalidate("model_text_reader_failed", "KeyError")
        assert session._first_failure == ("model_text_reader_failed", "KeyError")


# retfix (R-261): live job lr779-gen-cnt-04-r15 refused the `enhancer.candidate` read with an empty
# roster as `model_text_reader_unbound` and kept no value. The doubles below are labelled test
# replies; none is reader evidence.
EMPTY_ROSTER_ANSWER = {
    "field_id": "F1",
    "presence": "absent",
    "outside_roster": False,
    "indexes": [],
}
# Every stamped knowledge store binds the reader template digest (StoreReaderPolicy), so a prompt
# change makes the stores stale and needs a paid re-stamp (decision 928): both digests are pinned.
# The digest of the reader prompt before the empty-roster sentence was added (decision 927).
PRE_RETFIX_TEMPLATE_SHA256 = "631e1f5ef1ed5cc884a0631df1a967490d8d27b51cac9c21559a9a573b9bca4a"
# The digest of the reader prompt with the empty-roster sentence (rdrfix); the re-stamp binds it.
EMPTY_ROSTER_TEMPLATE_SHA256 = "81540e33fa8c55337c2755bd6806477fa0c68c6160b88f75280185e72749cb37"


def test_the_reader_prompt_states_the_empty_roster_rule_and_the_template_digest_follows_it():
    double = ScriptedReader()
    with job():
        reader(double).read([field()], ())
    system = double.calls[0]["system_text"]
    assert "With listed images, unknown alignment is null." in system
    assert (
        "With an empty image_indexes list there is no\n"
        "alignment to be unknown: outside_roster is true when the text refers to any image, "
        "otherwise\nfalse, and never null."
    ) in system
    assert hashlib.sha256(system.encode("utf-8")).hexdigest() == MODEL_TEXT_TEMPLATE_SHA256
    assert MODEL_TEXT_TEMPLATE_SHA256 == EMPTY_ROSTER_TEMPLATE_SHA256
    assert MODEL_TEXT_TEMPLATE_SHA256 != PRE_RETFIX_TEMPLATE_SHA256


def test_an_empty_roster_answer_of_false_is_accepted():
    with job():
        receipt = reader(ScriptedReader([EMPTY_ROSTER_ANSWER])).read([field()], ())
    assert receipt.fields[0].outside_roster is False and receipt.fields[0].presence == "absent"


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        (
            {**EMPTY_ROSTER_ANSWER, "outside_roster": None},
            "field=F1 presence=absent outside_roster=null unknown_indexes=-",
        ),
        (
            {**EMPTY_ROSTER_ANSWER, "outside_roster": True},
            "field=F1 presence=absent outside_roster=true unknown_indexes=-",
        ),
        (
            {**EMPTY_ROSTER_ANSWER, "presence": "unknown"},
            "field=F1 presence=unknown outside_roster=false unknown_indexes=-",
        ),
    ],
)
def test_an_unresolved_empty_roster_answer_stays_refused_and_records_its_values(answer, detail):
    secret = "PRIVATE-FIELD-TEXT"
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader([answer])).read([field(secret)], ())
    assert caught.value.code == "model_text_reader_unbound"
    assert caught.value.detail == detail == session.failure_detail
    assert session.failure == "model_text_reader_unbound"
    assert secret not in str(caught.value.detail)


def test_an_unknown_index_is_refused_and_its_position_recorded():
    answer = {
        "field_id": "F1",
        "presence": "absent",
        "outside_roster": False,
        "indexes": [{"index": 1, "verdict": "absent"}, {"index": 2, "verdict": "unknown"}],
    }
    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader([answer])).read([field()], ROSTER)
    assert caught.value.code == "model_text_reader_unknown"
    assert caught.value.unknown == (2,)
    assert caught.value.detail == "field=F1 presence=absent outside_roster=false unknown_indexes=2"


def test_a_mismatch_keeps_its_code_and_records_no_detail():
    answer = {
        "field_id": "F1",
        "presence": "present",
        "outside_roster": False,
        "indexes": [{"index": 1, "verdict": "affirmed"}, {"index": 2, "verdict": "absent"}],
    }
    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader([answer])).read([field()], ROSTER)
    assert (caught.value.code, caught.value.detail) == ("model_text_reader_mismatch", None)


@given(
    st.integers(min_value=0, max_value=3).flatmap(
        lambda size: st.tuples(
            st.just(size),
            st.sampled_from(["present", "absent", "unknown"]),
            st.sampled_from([True, False, None]),
            st.lists(
                st.sampled_from(["affirmed", "negated", "absent", "unknown"]),
                min_size=size,
                max_size=size,
            ),
        )
    )
)
def test_no_reply_ever_turns_an_unknown_into_a_pass(case):
    # Invariant: a read returns only when presence is known, outside_roster is false (or null with
    # listed images, presence absent and every image absent) and no listed image is unknown.
    size, presence, outside, verdicts = case
    answer = {
        "field_id": "F1",
        "presence": presence,
        "outside_roster": outside,
        "indexes": [{"index": n, "verdict": v} for n, v in enumerate(verdicts, 1)],
    }
    roster = tuple(chr(ord("a") + n) * 64 for n in range(size))
    with job():
        try:
            receipt = reader(ScriptedReader([answer])).read([field()], roster)
        except ModelTextReadingError as error:
            assert error.code.startswith("model_text_reader_")
            return
    stored = receipt.fields[0]
    assert stored.presence != "unknown"
    # b2fix: a null settles "no unaligned reference" only when nothing at all is referenced.
    assert stored.outside_roster is False or (
        stored.outside_roster is None
        and size > 0
        and stored.presence == "absent"
        and all(item.verdict == "absent" for item in stored.indexes)
    )
    assert all(item.verdict != "unknown" for item in stored.indexes)


# b2fix (R-261): live job lr779-gen-vn-02-r21 refused the `enhancer.candidate` read as
# `model_text_reader_unbound` with `presence=absent outside_roster=null unknown_indexes=-` and one
# listed reference image. The answers below are sanitized labelled test replies (no field text),
# shaped like the two recorded refusals; none is reader evidence.
VN02_ANSWER = {
    "field_id": "F1",
    "presence": "absent",
    "outside_roster": None,
    "indexes": [{"index": 1, "verdict": "absent"}],
}
# lr779-gen-cnt-02-r22: the reader said the candidate refers to an image although none is listed.
CNT02_ANSWER = {
    "field_id": "F1",
    "presence": "present",
    "outside_roster": True,
    "indexes": [],
}


def test_a_null_outside_roster_with_nothing_referenced_is_accepted_and_replays():
    roster = ROSTER[:1]
    configured = reader(ScriptedReader([VN02_ANSWER]))
    with job():
        receipt = configured.read([field()], roster)
    assert receipt.fields[0].outside_roster is None and receipt.fields[0].presence == "absent"
    assert replay(receipt, [field()], roster, configured)


def test_the_recorded_cnt02_reply_stays_refused_and_records_its_values():
    with job() as session, pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader([CNT02_ANSWER])).read([field()], ())
    assert caught.value.code == "model_text_reader_unbound"
    assert caught.value.detail == "field=F1 presence=present outside_roster=true unknown_indexes=-"
    assert session.failure == "model_text_reader_unbound"


def _answer(presence, outside, verdicts, field_id="F1"):
    return {
        "field_id": field_id,
        "presence": presence,
        "outside_roster": outside,
        "indexes": [{"index": n, "verdict": v} for n, v in enumerate(verdicts, 1)],
    }


@pytest.mark.parametrize(
    ("answer", "stated", "code"),
    [
        # Accepted: nothing referenced, whether outside_roster is false or null.
        (_answer("absent", None, ["absent"]), (), None),
        (_answer("absent", None, ["absent", "absent"]), (), None),
        (_answer("absent", False, ["absent", "absent"]), (), None),
        (_answer("present", False, ["affirmed", "absent"]), (1,), None),
        (_answer("present", False, ["negated", "absent"]), (1,), None),
        # A null never settles a reference that exists, or a presence or index not known.
        (_answer("absent", None, ["negated", "absent"]), (), "unbound"),
        (_answer("absent", None, ["affirmed", "absent"]), (1,), "unbound"),
        (_answer("present", None, ["affirmed", "absent"]), (1,), "unbound"),
        (_answer("present", None, ["negated", "absent"]), (1,), "unbound"),
        (_answer("present", None, ["absent", "absent"]), (), "unbound"),
        (_answer("unknown", None, ["absent", "absent"]), (), "unbound"),
        (_answer("unknown", False, ["absent", "absent"]), (), "unbound"),
        (_answer("absent", None, ["absent", "unknown"]), (), "unknown"),
        (_answer("absent", False, ["unknown", "absent"]), (), "unknown"),
        # A true outside_roster is never resolved, with or without a reference.
        (_answer("absent", True, ["absent", "absent"]), (), "unbound"),
        (_answer("present", True, ["affirmed", "absent"]), (1,), "unbound"),
        # The checks after resolution are unchanged: consistency and the writer's stated indexes.
        (_answer("absent", False, ["affirmed", "absent"]), (1,), "model_text_reader_reply_invalid"),
        (_answer("present", False, ["absent", "absent"]), (), "model_text_reader_reply_invalid"),
        (_answer("present", False, ["affirmed", "absent"]), (), "mismatch"),
        (_answer("present", False, ["affirmed", "absent"]), (2,), "mismatch"),
        (
            _answer("absent", False, ["absent", "absent"], field_id="F2"),
            (),
            "model_text_reader_reply_invalid",
        ),
        # Fewer answered indexes than listed images (the roster below has two images).
        (_answer("absent", None, ["absent"]), (), "model_text_reader_reply_invalid"),
    ],
)
def test_every_answer_field_is_checked_by_the_listed_roster_contract(answer, stated, code):
    # The roster has one image per answered index, except for the short-answer row.
    size = 2 if len(answer["indexes"]) == 1 and code is not None else len(answer["indexes"])
    roster = tuple(chr(ord("a") + n) * 64 for n in range(size))
    with job():
        if code is None:
            receipt = reader(ScriptedReader([answer])).read([field(indexes=stated)], roster)
            assert receipt.fields[0].presence == answer["presence"]
            return
        with pytest.raises(ModelTextReadingError) as caught:
            reader(ScriptedReader([answer])).read([field(indexes=stated)], roster)
    expected = code if code.startswith("model_text_reader_") else f"model_text_reader_{code}"
    assert caught.value.code == expected


def test_a_null_never_settles_an_empty_roster():
    with job(), pytest.raises(ModelTextReadingError) as caught:
        reader(ScriptedReader([_answer("absent", None, [])])).read([field()], ())
    assert caught.value.code == "model_text_reader_unbound"
