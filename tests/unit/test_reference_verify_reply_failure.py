"""R3-Q2-PARSERS (decisions 449, 450, 452; R-261): why the reference verifier refused a reply.

``vlm_reply_invalid`` keeps its hash-bound string and bundle; the run record gains a closed code and
a redacted, bounded excerpt (``reply_failure``) for any provider: the local Qwen path (the reply is
in hand) and a capturing Claude client (``ReferenceVerifierError.capture``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from contextlib import contextmanager
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_reference_verification import (
    VERDICTS,
    ReferenceVerifierError,
    VerifierReply,
    apply_reference_verdicts,
    parse_verdicts,
    parse_verdicts_with_code,
    qwen_reference_verifier,
    reference_verify_template,
)
from image_correction.generation_references import MAX_VERDICT_REASON_CHARACTERS
from image_correction.reply_failure_evidence import (
    CREDENTIAL_IN_REPLY,
    REFERENCE_VERIFY_FAILURE_CODES,
    ReferenceVerifyReplyFailure,
)
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.route_a_reply_failure import REDACTED
from tests.unit.claude_fixtures import DUMMY_KEY
from tests.unit.test_generation_reference_verification import (
    MODEL,
    ScriptedVerifier,
    _Client,
    _keep,
    _owned,
    raw,
    retrieved,
    verify,
    with_settings,
)

IDS = ["R1", "R2"]
# The template the test settings select (REFERENCE_VERIFICATION.template_id).
_SYSTEM = reference_verify_template("generation_reference_verify_v02").system
OK = {"reference_id": "R1", "verdict": "keep", "reason": "shows it"}
OK2 = {**OK, "reference_id": "R2"}


def verdicts_json(*entries: Any) -> str:
    return json.dumps({"verdicts": list(entries)})


CODES = {
    "keep them all": "not_json",
    "": "not_json",
    "[]": "not_object",
    '"text"': "not_object",
    '{"verdicts": [], "verdicts": []}': "duplicate_key",
    '{"verdicts": NaN}': "non_finite_number",
    '{"verdicts": ' + "[" * 40 + "]" * 40 + "}": "json_too_deep",
    "x" * 70_000: "reply_too_large",
    json.dumps({"verdicts": [OK, OK2], "note": "all good"}): "schema_violation:verdicts",
    json.dumps({"other": []}): "schema_violation:verdicts",
    '{"verdicts": "no"}': "schema_violation:verdicts",
    verdicts_json(): "schema_violation:coverage",
    verdicts_json(OK): "schema_violation:coverage",
    verdicts_json(OK, OK2, OK2): "schema_violation:coverage",
    verdicts_json("keep", OK2): "schema_violation:entry",
    verdicts_json({**OK, "extra": 1}, OK2): "schema_violation:entry",
    verdicts_json({"reference_id": "R1", "verdict": "keep"}, OK2): "schema_violation:entry",
    verdicts_json({**OK, "reference_id": "R9"}, OK2): "schema_violation:reference_id",
    verdicts_json({**OK, "reference_id": 1}, OK2): "schema_violation:reference_id",
    verdicts_json(OK, OK): "schema_violation:reference_id",
    verdicts_json({**OK, "verdict": "maybe"}, OK2): "schema_violation:verdict",
    verdicts_json({**OK, "verdict": None}, OK2): "schema_violation:verdict",
    verdicts_json({**OK, "reason": "  "}, OK2): "schema_violation:reason",
    verdicts_json({**OK, "reason": 5}, OK2): "schema_violation:reason",
    verdicts_json({**OK, "reason": "x" * (MAX_VERDICT_REASON_CHARACTERS + 1)}, OK2): (
        "schema_violation:reason"
    ),
}


@pytest.mark.parametrize(
    "content",
    sorted(CODES, key=len),
    ids=[f"{index}-{CODES[item]}" for index, item in enumerate(sorted(CODES, key=len))],
)
def test_the_parser_names_the_first_defect_with_a_closed_code(content: str) -> None:
    parsed, code = parse_verdicts_with_code(content, IDS)
    assert parsed is None and code == CODES[content]
    assert code in REFERENCE_VERIFY_FAILURE_CODES
    assert parse_verdicts(content, IDS) is None


def test_a_valid_reply_has_no_code_and_a_non_text_reply_is_not_json() -> None:
    good = verdicts_json(OK2, OK)
    assert parse_verdicts_with_code(good, IDS) == (
        {"R1": ("keep", "shows it"), "R2": ("keep", "shows it")},
        None,
    )
    assert parse_verdicts_with_code(5, IDS) == (None, "not_json")  # type: ignore[arg-type]


def test_the_size_ceiling_is_65536_characters_not_bytes() -> None:
    entry = verdicts_json(OK, OK2)
    padded = entry + " " * (65_536 - len(entry))
    assert parse_verdicts_with_code(padded, IDS)[1] is None
    assert parse_verdicts_with_code(padded + " ", IDS) == (None, "reply_too_large")
    # A valid reply of more than 65536 UTF-8 bytes but fewer characters is still read.
    ids = [f"R{index}" for index in range(1, 65)]
    wide = json.dumps(
        {
            "verdicts": [
                {
                    "reference_id": item,
                    "verdict": "keep",
                    "reason": "€" * MAX_VERDICT_REASON_CHARACTERS,
                }
                for item in ids
            ]
        },
        ensure_ascii=False,
    )
    assert len(wide) < 65_536 < len(wide.encode("utf-8"))
    assert parse_verdicts_with_code(wide, ids)[1] is None
    assert _oracle(wide, ids) is not None


def test_a_lone_surrogate_is_measured_and_parsed_as_before_never_raised_on() -> None:
    # ``str.encode("utf-8")`` raises on a lone surrogate; the old parser measured characters, so
    # the strict reader must measure with ``surrogatepass`` and keep the old accept set.
    lone = "\ud800"
    good = json.dumps({"verdicts": [{**OK, "reason": f"a{lone}b"}, OK2]}, ensure_ascii=False)
    assert lone in good and json.loads(good)["verdicts"][0]["reason"] == f"a{lone}b"
    assert parse_verdicts_with_code(good, IDS) == (
        {"R1": ("keep", f"a{lone}b"), "R2": ("keep", "shows it")},
        None,
    )
    assert parse_verdicts_with_code(good, IDS)[0] == _oracle(good, IDS)
    # Raw (unescaped) in the text, and a surrogate-only reply, are a parse result, not an exception.
    raw_text = (
        '{"verdicts": [{"reference_id": "R1", "verdict": "keep", "reason": "a' + lone + '"}]}'
    )
    assert parse_verdicts_with_code(raw_text, ["R1"])[1] is None
    assert parse_verdicts_with_code(lone, IDS) == (None, "not_json")
    # Over the ceiling it is still `reply_too_large`.
    assert parse_verdicts_with_code(lone * 65_537, IDS) == (None, "reply_too_large")


def _oracle(content: str, reference_ids: Sequence[str]) -> dict[str, tuple[str, str]] | None:
    """The parser as it was before the failure codes (kept here as the reference)."""

    from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

    if not isinstance(content, str) or len(content) > 65_536:
        return None

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate key")
            value[key] = item
        return value

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite value")

    try:
        payload = loads_bounded(
            content,
            max_depth=MAX_REQUEST_JSON_DEPTH,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or set(payload) != {"verdicts"}:
        return None
    entries = payload["verdicts"]
    if not isinstance(entries, list) or len(entries) != len(reference_ids):
        return None
    known = set(reference_ids)
    result: dict[str, tuple[str, str]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"reference_id", "verdict", "reason"}:
            return None
        reference_id, verdict, reason = entry["reference_id"], entry["verdict"], entry["reason"]
        if (
            not isinstance(reference_id, str)
            or reference_id not in known
            or reference_id in result
            or not isinstance(verdict, str)
            or verdict not in VERDICTS
            or not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > MAX_VERDICT_REASON_CHARACTERS
        ):
            return None
        result[reference_id] = (verdict, reason)
    return result if set(result) == known else None


SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-3, 3),
    st.sampled_from(["", " ", "R1", "R2", "R9", "keep"]),
)
ENTRIES = st.one_of(
    st.builds(
        lambda i, v, r: {"reference_id": i, "verdict": v, "reason": r},
        st.sampled_from(["R1", "R2", "R9", 1]),
        st.sampled_from([*VERDICTS, "maybe", None]),
        st.sampled_from(["ok", "", "  ", 5, "x" * (MAX_VERDICT_REASON_CHARACTERS + 1)]),
    ),
    st.dictionaries(
        st.sampled_from(["reference_id", "verdict", "reason", "x"]), SCALARS, max_size=4
    ),
    SCALARS,
)
CONTENT = st.one_of(
    st.text(max_size=60),
    st.lists(ENTRIES, max_size=4).map(lambda entries: json.dumps({"verdicts": entries})),
    st.lists(ENTRIES, max_size=4).map(lambda entries: json.dumps({"verdicts": entries, "x": 1})),
    st.lists(ENTRIES, max_size=4).map(json.dumps),
    # Lone surrogates (st.text never yields them): the size check must measure, not raise.
    st.text(alphabet=st.characters(categories=["Cs"]), max_size=5).map(
        lambda lone: json.dumps(
            {"verdicts": [{**OK, "reason": "a" + lone}, OK2]}, ensure_ascii=False
        )
    ),
)


@given(CONTENT)
def test_property_the_code_variant_accepts_exactly_what_the_old_parser_accepted(
    content: str,
) -> None:
    parsed, code = parse_verdicts_with_code(content, IDS)
    assert parsed == _oracle(content, IDS) == parse_verdicts(content, IDS)
    assert (parsed is None) == (code is not None)
    assert code is None or code in REFERENCE_VERIFY_FAILURE_CODES


# The run record -------------------------------------------------------------------------------


def run(answer: Any, **settings: Any) -> Any:
    bundle, images, ledger = retrieved()
    verifier = ScriptedVerifier(answer)
    result = verify(verifier, bundle, images, ledger, settings=with_settings(**settings))
    return result, verifier, (bundle, images, ledger)


def test_an_invalid_reply_keeps_its_failure_string_and_adds_a_code_and_excerpt() -> None:
    content = verdicts_json({**OK, "verdict": "maybe"}, OK2)
    result, _, _ = run(lambda ids, _c: raw(content), reply_excerpt_bytes=512)

    assert result.status == "unavailable" and result.failure == "vlm_reply_invalid"
    failure = result.reply_failure
    assert isinstance(failure, ReferenceVerifyReplyFailure)
    assert (failure.code, failure.excerpt, failure.cut) == (
        "schema_violation:verdict",
        content,
        False,
    )
    assert failure.cap_bytes == 512 and failure.schema_version == 1
    block = result.evidence["reply_failure"]
    assert block == failure.model_dump(mode="json")
    assert block["excerpt_sha256"] == hashlib.sha256(content.encode()).hexdigest()
    assert result.evidence["status"] == "unavailable"
    assert result.evidence["failure"] == "vlm_reply_invalid"
    # The record parses back under the role's schema.
    assert ReferenceVerifyReplyFailure.model_validate(block) == failure


@pytest.mark.parametrize("cap", [0, 8, 64, 512, 16_384])
def test_the_excerpt_follows_the_profile_cap_and_never_the_bundle(cap: int) -> None:
    content = "not json " + "y" * 2000
    result, _, _ = run(lambda ids, _c: raw(content), reply_excerpt_bytes=cap)
    failure = result.reply_failure
    assert failure is not None and failure.code == "not_json" and failure.cap_bytes == cap
    if cap == 0:
        assert failure.excerpt is None and "excerpt" in result.evidence["reply_failure"]
    else:
        assert failure.excerpt == content[:cap] and failure.cut is (cap < len(content))
    # The hash-bound bundle is the one the failure string alone produces, whatever the cap.
    baseline, _, (bundle, _, _) = run(lambda ids, _c: raw(content), reply_excerpt_bytes=0)
    assert result.bundle.sha256 == baseline.bundle.sha256
    assert "y" * 20 not in result.bundle.model_dump_json()
    rebuilt = apply_reference_verdicts(
        bundle,
        verdicts=None,
        failure="vlm_reply_invalid",
        vlm_stage="verification",
        template_id="generation_reference_verify_v02",
        vlm_model=MODEL,
        calls=1,
        reply_sha256s=(hashlib.sha256(content.encode()).hexdigest(),),
    )
    assert rebuilt.sha256 == result.bundle.sha256


def test_the_sent_system_text_and_payload_are_redacted_from_the_excerpt() -> None:
    def answer(ids: list[str], _call: int) -> VerifierReply:
        return raw("I will answer. " + _SYSTEM + " Request: " + sent[0] + " END")

    sent: list[str] = []
    bundle, images, ledger = retrieved()
    verifier = ScriptedVerifier(answer)
    original = verifier.__call__

    def spy(**kwargs: Any) -> VerifierReply:
        sent.append(kwargs["user_text"])
        return original(**kwargs)

    result = verify(spy, bundle, images, ledger, settings=with_settings(reply_excerpt_bytes=16_384))
    failure = result.reply_failure
    assert failure is not None and failure.excerpt is not None
    assert failure.excerpt == f"I will answer. {REDACTED} Request: {REDACTED} END"
    assert failure.redactions == 2


def test_a_reply_quoting_only_a_reference_subject_or_keyword_is_redacted() -> None:
    bundle, images, ledger = retrieved()
    subject = bundle.references[0].subject
    queries = {item.query for item in bundle.keywords}
    assert subject and queries
    for quoted in (subject, *queries):
        content = f"not json, about {quoted} only"
        result = verify(
            ScriptedVerifier(lambda ids, _c, text=content: raw(text)),
            bundle,
            images,
            ledger,
            settings=with_settings(reply_excerpt_bytes=512),
        )
        failure = result.reply_failure
        assert failure is not None and failure.excerpt is not None
        assert quoted not in failure.excerpt and REDACTED in failure.excerpt
        assert failure.redactions >= 1


def test_a_credential_shape_in_the_reply_is_replaced_in_the_run_record() -> None:
    content = "oops sk-ant-api03-abcdefghijklmnop"
    result, _, _ = run(lambda ids, _c: raw(content), reply_excerpt_bytes=512)
    assert result.reply_failure is not None
    assert result.reply_failure.excerpt == f"oops {REDACTED}"
    assert "sk-ant" not in json.dumps(result.evidence)


def test_a_valid_run_and_other_failures_carry_no_reply_failure() -> None:
    ok, _, _ = run(None)
    assert ok.status == "verified" and ok.reply_failure is None
    assert "reply_failure" not in ok.evidence
    unbound, _, _ = run(lambda ids, _c: VerifierReply(_keep(ids).content, "0" * 64, MODEL))
    assert unbound.failure == "vlm_reply_unbound" and unbound.reply_failure is None
    timeout, _, _ = run(lambda _i, _c: ReferenceVerifierError("timeout"))
    assert timeout.failure == "vlm_timeout" and timeout.reply_failure is None
    assert "reply_failure" not in timeout.evidence


def test_a_record_that_cannot_be_built_never_changes_the_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("cannot build")

    monkeypatch.setattr(
        "image_correction.generation_reference_verification.role_reply_failure", broken
    )
    result, _, _ = run(lambda ids, _c: raw("not json"), reply_excerpt_bytes=512)
    assert result.status == "unavailable" and result.failure == "vlm_reply_invalid"
    assert result.reply_failure is None and "reply_failure" not in result.evidence


def test_only_the_first_refused_reply_is_kept() -> None:
    def answer(ids: list[str], call: int) -> VerifierReply:
        return _keep(ids) if call == 0 else raw("second chunk is not json")

    bundle, images, ledger = retrieved()
    result = verify(
        ScriptedVerifier(answer),
        bundle,
        images,
        ledger,
        settings=with_settings(max_references_per_call=1, reply_excerpt_bytes=512),
    )
    assert result.failure == "vlm_reply_invalid"
    assert result.reply_failure is not None
    assert result.reply_failure.excerpt == "second chunk is not json"


# Any provider ---------------------------------------------------------------------------------


def test_the_local_qwen_path_records_its_own_raw_text() -> None:
    content = '{"verdicts": [], "verdicts": []}'
    client = _Client(_owned(content))

    @contextmanager
    def lease() -> Any:
        yield client

    bundle, images, ledger = retrieved()
    result = verify(
        qwen_reference_verifier(lease),
        bundle,
        images,
        ledger,
        settings=with_settings(reply_excerpt_bytes=512),
    )
    assert result.failure == "vlm_reply_invalid"
    assert result.reply_failure is not None
    assert (result.reply_failure.code, result.reply_failure.excerpt) == ("duplicate_key", content)


def failing_with(capture: ReplyCapture, code: str = "response_failure") -> Any:
    return lambda _ids, _call: ReferenceVerifierError(code, capture=capture)


def test_a_claude_reply_the_client_discarded_is_recorded_through_the_capture() -> None:
    text = '{"verdicts": []}'
    result, _, _ = run(failing_with(ReplyCapture(code=None, text=text)), reply_excerpt_bytes=512)
    # The provider failure string is unchanged; the capture adds the cause and the text, named by
    # the same strict parser as a local reply.
    assert result.failure == "vlm_response_failure"
    assert result.reply_failure is not None
    assert (result.reply_failure.code, result.reply_failure.excerpt) == (
        "schema_violation:coverage",
        text,
    )

    cut, _, _ = run(failing_with(ReplyCapture(code="truncated", text=None)))
    assert cut.reply_failure is not None
    assert (cut.reply_failure.code, cut.reply_failure.excerpt) == ("truncated", None)


def test_a_claude_reply_that_held_the_key_leaves_only_the_credential_code() -> None:
    capture = ReplyCapture(code=CREDENTIAL_IN_REPLY, text=None)
    result, _, _ = run(failing_with(capture), reply_excerpt_bytes=512)
    assert result.reply_failure is not None
    assert (result.reply_failure.code, result.reply_failure.excerpt) == (CREDENTIAL_IN_REPLY, None)
    assert DUMMY_KEY not in json.dumps(result.evidence)


def test_an_empty_capture_records_nothing() -> None:
    result, _, _ = run(failing_with(ReplyCapture(code=None, text=None)))
    assert result.failure == "vlm_response_failure" and result.reply_failure is None
