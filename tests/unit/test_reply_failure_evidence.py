"""R3-Q2-PARSERS (decisions 449, 450, 452; R-261): the provider-neutral reply-failure evidence.

The leaf reuses route A's redaction, credential shapes and record validators; these tests pin what
is shared (the generic codes, the credential code, route A's own set), the per-role closed code
sets, the versioned record, the byte cap, the seam that takes a reply from any provider (its own
text, or the capture of a wrapped Claude client) and the redaction properties.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_selection_schema import (
    REPLY_FAILURE_CODES,
    REPLY_PARSER_CODES,
    REPLY_PROVIDER_CODES,
    REPLY_UNCLASSIFIED,
    ReplyFailureRecord,
)
from image_correction.merged_vlm_equivalence import EquivalenceReplyCode, EquivalenceReplyError
from image_correction.reply_failure_evidence import (
    CREDENTIAL_IN_REPLY,
    EQUIVALENCE_CONTRACT_CODES,
    EQUIVALENCE_FAILURE_CODES,
    GENERIC_PARSER_CODES,
    REFERENCE_VERIFY_FAILURE_CODES,
    EquivalenceReplyFailure,
    ReferenceVerifyReplyFailure,
    role_reply_failure,
    vouched,
)
from image_correction.route_a_credential_shape import contains_key, credential_shaped
from image_correction.route_a_reply_capture import CREDENTIAL_IN_REPLY as CAPTURE_CREDENTIAL
from image_correction.route_a_reply_capture import (
    ReplyCapture,
    capturing,
    capturing_client_factory,
)
from image_correction.route_a_reply_failure import REDACTED, redact
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import DUMMY_KEY, FakeClient, FakeFactory, message

CAP = 512
ROLES = (ReferenceVerifyReplyFailure, EquivalenceReplyFailure)


# The shared vocabulary ------------------------------------------------------------------------


def test_route_a_keeps_its_own_closed_code_set_byte_identical() -> None:
    assert REPLY_PARSER_CODES == (
        "reply_too_large",
        "not_json",
        "json_too_deep",
        "duplicate_key",
        "non_finite_number",
        "not_object",
        "schema_violation:keys",
        "schema_violation:picks",
        "schema_violation:reason",
        "schema_violation:reading",
        "schema_violation:relations",
        "unknown_concept_id",
    )
    union = (*REPLY_PARSER_CODES, *REPLY_PROVIDER_CODES, REPLY_UNCLASSIFIED)
    assert union == REPLY_FAILURE_CODES
    assert ReplyFailureRecord.allowed_codes == REPLY_FAILURE_CODES


def test_the_generic_codes_are_route_as_and_the_credential_code_is_the_wrappers() -> None:
    assert REPLY_PARSER_CODES[: len(GENERIC_PARSER_CODES)] == GENERIC_PARSER_CODES
    assert CREDENTIAL_IN_REPLY == CAPTURE_CREDENTIAL
    assert CREDENTIAL_IN_REPLY in REPLY_PROVIDER_CODES


@pytest.mark.parametrize("codes", [REFERENCE_VERIFY_FAILURE_CODES, EQUIVALENCE_FAILURE_CODES])
def test_a_role_set_is_closed_unique_and_holds_the_provider_codes(codes: tuple[str, ...]) -> None:
    assert len(set(codes)) == len(codes)
    assert set(GENERIC_PARSER_CODES) <= set(codes)
    assert set(REPLY_PROVIDER_CODES) <= set(codes) and REPLY_UNCLASSIFIED in codes
    # A code of another role (or of route A's schema) is not in this role's set.
    assert "unknown_concept_id" not in codes and "schema_violation:picks" not in codes


def test_the_equivalence_contract_codes_are_exactly_the_parsers_remaining_codes() -> None:
    contract = set(get_args(EquivalenceReplyCode)) - {"response_too_large", "not_json"}
    assert set(EQUIVALENCE_CONTRACT_CODES) == contract


@pytest.mark.parametrize("code", get_args(EquivalenceReplyCode))
def test_every_equivalence_reply_code_has_a_recordable_failure_code(code: Any) -> None:
    assert EquivalenceReplyError(code).failure_code in EQUIVALENCE_FAILURE_CODES


def test_a_finer_failure_code_replaces_the_bare_not_json() -> None:
    error = EquivalenceReplyError("not_json", "duplicate_key")
    assert (error.code, error.failure_code) == ("not_json", "duplicate_key")


# The role record ------------------------------------------------------------------------------


def make(role: Any, code: str | None, text: str | None, cap: int = CAP, forbidden: Any = ()) -> Any:
    return role_reply_failure(role, code, text, cap, forbidden)


@pytest.mark.parametrize("role", ROLES)
def test_the_record_is_versioned_and_carries_its_cap(role: Any) -> None:
    record = make(role, "not_json", "plain words")
    dumped = record.model_dump(mode="json")
    assert dumped["schema_version"] == 1 and dumped["cap_bytes"] == CAP
    assert dumped["code"] == "not_json" and dumped["excerpt"] == "plain words"
    assert dumped["excerpt_sha256"] == hashlib.sha256(b"plain words").hexdigest()
    assert role.model_validate(dumped) == record
    with pytest.raises(ValidationError):
        role.model_validate({**dumped, "schema_version": 2})


def test_a_code_of_the_other_role_is_recorded_as_unclassified_never_invented() -> None:
    reference = make(ReferenceVerifyReplyFailure, "schema_violation:verdict", "x")
    assert reference.code == "schema_violation:verdict"
    assert make(EquivalenceReplyFailure, "schema_violation:verdict", "x").code == REPLY_UNCLASSIFIED
    assert make(ReferenceVerifyReplyFailure, "pair_ids", "x").code == REPLY_UNCLASSIFIED
    assert make(EquivalenceReplyFailure, "pair_ids", "x").code == "pair_ids"
    assert make(EquivalenceReplyFailure, None, "x").code == REPLY_UNCLASSIFIED
    assert make(EquivalenceReplyFailure, "made up", "x").code == REPLY_UNCLASSIFIED


@pytest.mark.parametrize("role", ROLES)
def test_the_schema_refuses_an_unknown_code_an_oversize_excerpt_and_a_credential(role: Any) -> None:
    good = make(role, "not_json", "abcdef").model_dump(mode="json")
    for change in (
        {"code": "made_up"},
        {"cap_bytes": 3},
        {"excerpt": "sk-ant-api03-abcdefghijklmnop", "excerpt_bytes": 29},
        {"excerpt_sha256": "0" * 64},
    ):
        with pytest.raises(ValidationError):
            role.model_validate({**good, **change})
    with pytest.raises(ValidationError):
        role.model_validate({k: v for k, v in good.items() if k != "cap_bytes"})
    with pytest.raises(ValidationError):
        role.model_validate({**good, "extra": 1})


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("cap", [0, 1, 7, 64, 512])
def test_the_excerpt_never_exceeds_the_profile_cap(role: Any, cap: int) -> None:
    text = "résumé " * 200
    record = make(role, "not_json", text, cap)
    assert record.cap_bytes == cap
    if cap == 0:
        assert (record.excerpt, record.excerpt_bytes, record.excerpt_sha256) == (None, 0, None)
        return
    assert record.excerpt is not None and record.excerpt_bytes <= cap
    assert record.cut is True and text.startswith(record.excerpt)


def test_a_large_measurement_cap_keeps_the_whole_redacted_reply() -> None:
    text = json.dumps(
        {"verdicts": [{"reference_id": "R1", "reason": "é" * 3000}]}, ensure_ascii=False
    )
    record = make(ReferenceVerifyReplyFailure, "not_json", text, 16_384)
    assert record.excerpt == text and record.cut is False


@pytest.mark.parametrize("role", ROLES)
def test_the_sent_texts_are_redacted_before_the_cut(role: Any) -> None:
    system, payload = "SYSTEM " * 30, '{"request_text":"a private user request about cats"}'
    reply = f"echo {system} then {payload} done"
    record = make(role, "not_json", reply, 40, (system, payload))
    assert record.excerpt is not None
    assert "SYSTEM" not in record.excerpt and "private user request" not in record.excerpt
    assert record.excerpt.startswith("echo " + REDACTED)
    # A prefix of the echo cannot survive at the cut edge either.
    edge = make(role, "not_json", "x" * 30 + system, 34, (system,))
    assert edge.excerpt is not None and "SYS" not in edge.excerpt


@pytest.mark.parametrize("role", ROLES)
def test_a_credential_shape_is_replaced_and_never_stored(role: Any) -> None:
    record = make(
        role, "not_json", "see sk-ant-api03-abcdefghijklmnop and Bearer abcdefghijklmnop1234"
    )
    assert record.excerpt == f"see {REDACTED} and {REDACTED}" and record.redactions == 2
    assert not credential_shaped(record.excerpt)


# Properties -----------------------------------------------------------------------------------

TEXT = st.text(alphabet=st.characters(blacklist_categories=["Cs"]), max_size=300)
KEY_CHARS = st.sampled_from(list("abcdefghijklmnopqrstuvwxyz0123456789_-"))


@given(TEXT, st.integers(min_value=0, max_value=600), st.sampled_from(ROLES))
def test_property_the_excerpt_is_within_the_cap_valid_utf8_and_revalidates(
    text: str, cap: int, role: Any
) -> None:
    record = make(role, "not_json", text, cap)
    if record.excerpt is not None:
        assert record.excerpt_bytes == len(record.excerpt.encode("utf-8")) <= cap
    assert role.model_validate(record.model_dump(mode="json")) == record


@given(
    st.lists(KEY_CHARS, min_size=8, max_size=30),
    TEXT,
    TEXT,
    st.sampled_from(["sk-ant-", "SK-ANT-", "sk-ant-api03-"]),
    st.sampled_from(ROLES),
)
def test_property_no_key_shape_survives_into_a_role_record(
    body: list[str], before: str, after: str, prefix: str, role: Any
) -> None:
    token = prefix + "".join(body)
    record = make(role, "not_json", f"{before}|{token}|{after}", 4096)
    assert record.excerpt is not None
    assert not credential_shaped(record.excerpt) and token not in record.excerpt


@given(
    st.text(min_size=3, max_size=40, alphabet=st.characters(blacklist_categories=["Cs"])),
    TEXT,
    TEXT,
    st.sampled_from(ROLES),
)
def test_property_a_forbidden_fragment_never_survives_even_json_escaped(
    fragment: str, before: str, after: str, role: Any
) -> None:
    for form in (
        fragment,
        json.dumps(fragment)[1:-1],
        json.dumps(fragment, ensure_ascii=False)[1:-1],
    ):
        record = make(role, "not_json", f"{before}{form}{after}", 4096, (fragment,))
        assert record.excerpt is not None
        text, _ = redact(f"{before}{form}{after}", (fragment,))
        assert record.excerpt == text
        assert REDACTED in record.excerpt


@given(
    st.sampled_from([None, "not_json", "truncated", "made up", CREDENTIAL_IN_REPLY]),
    st.sampled_from([None, "plain", "other"]),
    st.sampled_from([None, "plain", "other"]),
    st.sampled_from([None, "truncated", "model_mismatch", CREDENTIAL_IN_REPLY]),
)
def test_property_the_seam_never_returns_text_the_wrapper_did_not_vouch_for(
    code: str | None, text: str | None, captured: str | None, captured_code: str | None
) -> None:
    capture = ReplyCapture(code=captured_code, text=captured)
    new_code, new_text = vouched(code, text, capture)
    if captured_code == CREDENTIAL_IN_REPLY:
        assert (new_code, new_text) == (CREDENTIAL_IN_REPLY, None)
    elif new_text is not None:
        assert new_text == captured
    assert vouched(code, text, None) == (code, text)


# The seam: any provider -----------------------------------------------------------------------


def test_a_provider_with_the_reply_in_hand_needs_no_capture() -> None:
    record = role_reply_failure(
        ReferenceVerifyReplyFailure, "not_json", "local qwen text", CAP, (), capture=None
    )
    assert record.excerpt == "local qwen text"


def test_a_text_the_wrapper_did_not_read_verbatim_is_dropped() -> None:
    capture = ReplyCapture(code=None, text="what the wrapper read")
    record = role_reply_failure(
        EquivalenceReplyFailure, "not_json", "something else", CAP, (), capture=capture
    )
    assert record.excerpt is None and record.code == "not_json"


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.asyncio
async def test_a_wrapped_claude_reply_feeds_the_same_seam(role: Any) -> None:
    reply = message('{"verdicts": "no"}')
    fake = FakeFactory(FakeClient(reply))
    factory = capturing_client_factory(fake, reply.model)  # type: ignore[arg-type]
    client = await factory(
        api_key=DUMMY_KEY,
        base_url="https://x.invalid",
        timeout=1.0,
        max_retries=0,
        max_response_bytes=4096,
    )
    with capturing() as seen:
        await client.messages.create(model="m")
    record = role_reply_failure(role, None, None, CAP, (), capture=seen)
    assert (record.code, record.excerpt) == (REPLY_UNCLASSIFIED, '{"verdicts": "no"}')

    truncated = message('{"verdicts": ', stop="max_tokens")
    fake = FakeFactory(FakeClient(truncated))
    factory = capturing_client_factory(fake, truncated.model)  # type: ignore[arg-type]
    client = await factory(
        api_key=DUMMY_KEY,
        base_url="https://x.invalid",
        timeout=1.0,
        max_retries=0,
        max_response_bytes=4096,
    )
    with capturing() as seen:
        await client.messages.create(model="m")
    cut = role_reply_failure(role, None, None, CAP, (), capture=seen)
    assert (cut.code, cut.excerpt) == ("truncated", None)


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.asyncio
async def test_a_wrapped_claude_reply_holding_the_key_leaves_only_the_credential_code(
    role: Any,
) -> None:
    leaked = message(f'{{"reason": "{DUMMY_KEY}"}}')
    fake = FakeFactory(FakeClient(leaked))
    factory = capturing_client_factory(fake, leaked.model)  # type: ignore[arg-type]
    client = await factory(
        api_key=DUMMY_KEY,
        base_url="https://x.invalid",
        timeout=1.0,
        max_retries=0,
        max_response_bytes=4096,
    )
    with capturing() as seen:
        await client.messages.create(model="m")
    assert contains_key(f'{{"reason": "{DUMMY_KEY}"}}', DUMMY_KEY)
    # Even when the parser still holds its own copy of the text, the key never reaches the record.
    record = role_reply_failure(
        role, "not_json", f'{{"reason": "{DUMMY_KEY}"}}', CAP, (), capture=seen
    )
    assert (record.code, record.excerpt) == (CREDENTIAL_IN_REPLY, None)
    assert DUMMY_KEY not in record.model_dump_json()
