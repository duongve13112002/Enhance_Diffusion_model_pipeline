"""R3-ROUTEA-REPLY-INVALID: every route-A ``reply_invalid`` keeps a closed cause and a safe excerpt.

Run 439 ended a keyword ``reply_invalid`` and kept neither the parse reason nor the reply. Now a
``reply_invalid`` row carries ``reply_failure``: one code of the closed set (the real cause, from
the parser or from the Claude client), and a redacted excerpt of the reply cut to the profile's
``reply_excerpt_bytes`` with its digest. Doubles are labelled (scripted Claude client with the real
transport, scripted pool client); nothing here is live evidence. CPU only, no network.

Invariants under test: every code is reachable by a real reply, ``parse`` and ``parse_with_code``
never disagree, an excerpt never exceeds the cap or splits a character, and an excerpt never holds
the prompt, the payload or a credential-shaped token.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import unicodedata
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_client import ClaudeHttp200Error, _response_text
from image_correction.concept_selection_prompts import (
    MAX_REPLY_BYTES,
    REGISTRY,
    wire_ids,
)
from image_correction.concept_selection_schema import (
    PICKED,
    REPLY_FAILURE_CODES,
    REPLY_INVALID,
    REPLY_PARSER_CODES,
    REPLY_PROVIDER_CODES,
    REPLY_UNCLASSIFIED,
    ConceptSelectionRecord,
    ReplyFailureRecord,
    parse_record,
)
from image_correction.generation_concept_selection import PromptSources, _provider_code
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_credential_shape import contains_key, credential_shaped, fold
from image_correction.route_a_reply_capture import (
    CREDENTIAL_IN_REPLY,
    ReplyCapture,
    capturing,
    capturing_client_factory,
    classify_message,
)
from image_correction.route_a_reply_failure import (
    REDACTED,
    build_excerpt,
    redact,
    reply_failure_row,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import DUMMY_KEY, FakeClient, FakeFactory, message
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, reply, stage_for
from tests.unit.test_generation_concept_selection import run
from tests.unit.test_route_a_ordering import CONTEXT, RETIRED_SPELLING, sha

pytestmark = pytest.mark.usefixtures("no_network")

CLAUDE = claude_settings()

GOOD = {"reading": "The query names it.", "relations": {"C1": "same", "C2": "unrelated"}}
IDS = wire_ids(2)
RELATIONS_PROMPT = REGISTRY["concept_select_guard_pc_r1"]
PICKS_PROMPT = REGISTRY["concept_select_guard_pa_r1"]
RELATIONS_ONLY_PROMPT = REGISTRY["concept_select_guard_pb_r1"]
PICK_SET = ("same",)


def with_(**changes: Any) -> str:
    return json.dumps({**GOOD, **changes})


def parsed(prompt: Any, content: str) -> tuple[Any, str | None]:
    return prompt.parse_with_code(content, IDS, 200, PICK_SET if prompt.reply != "picks" else ())


# The parser names the first defect of a reply.

PARSER_CASES = {
    "reply_too_large": " " * (MAX_REPLY_BYTES + 1) + json.dumps(GOOD),
    "not_json": "```json\n" + json.dumps(GOOD) + "\n```",
    "not_json_truncated": '{"reading": "r", "relations": {"C1": "same"}',
    "not_json_empty": "",
    "duplicate_key": '{"reading": "r", "reading": "s", "relations": {"C1": "same"}}',
    "non_finite_number": '{"reading": "r", "relations": {"C1": NaN, "C2": "same"}}',
    "json_too_deep": "[" * 400 + "]" * 400,
    "not_object": "[]",
    "schema_violation:keys": with_(confidence=0.9),
    "schema_violation:reading_blank": with_(reading="  "),
    "schema_violation:reading_long": with_(reading="r" * 201),
    "schema_violation:reading_type": with_(reading=7),
    "schema_violation:relations_type": with_(relations=["C1"]),
    "schema_violation:relations_missing": with_(relations={"C1": "same"}),
    "schema_violation:relations_label": with_(relations={"C1": "Same", "C2": "unrelated"}),
    "schema_violation:relations_value_type": with_(relations={"C1": 1, "C2": "unrelated"}),
    "unknown_concept_id": with_(relations={"C1": "same", "C2": "same", "C3": "same"}),
    "unknown_concept_id_case": with_(relations={"c1": "same", "c2": "same"}),
}


@pytest.mark.parametrize("case", sorted(PARSER_CASES))
def test_the_relations_parser_names_the_first_defect(case: str) -> None:
    result, code = parsed(RELATIONS_PROMPT, PARSER_CASES[case])

    assert result is None
    assert code == _expected(case)
    assert code in REPLY_PARSER_CODES
    assert RELATIONS_PROMPT.parse(PARSER_CASES[case], IDS, 200, PICK_SET) is None


def _expected(case: str) -> str:
    """The code a case stands for (the suffix after ``_`` only disambiguates cases)."""

    for code in REPLY_PARSER_CODES:
        if case == code or case.startswith(code + "_"):
            return code
    raise AssertionError(case)


def test_a_valid_reply_has_no_code() -> None:
    result, code = parsed(RELATIONS_PROMPT, json.dumps(GOOD))

    assert code is None and result is not None and result.picks == ("C1",)


@pytest.mark.parametrize(
    ("content", "code"),
    [
        ('{"picks": "C1", "reason": "r"}', "schema_violation:picks"),
        ('{"picks": ["C1", "C1"], "reason": "r"}', "schema_violation:picks"),
        ('{"picks": ["C1", "C2", "C1"], "reason": "r"}', "schema_violation:picks"),
        ('{"picks": [1], "reason": "r"}', "schema_violation:picks"),
        ('{"picks": [["C1"]], "reason": "r"}', "schema_violation:picks"),
        ('{"picks": ["C3"], "reason": "r"}', "unknown_concept_id"),
        ('{"picks": ["C1"], "reason": ""}', "schema_violation:reason"),
        ('{"picks": ["C1"]}', "schema_violation:keys"),
        ('{"picks": ["C1"], "reason": "r"}', None),
    ],
)
def test_the_picks_parser_names_the_first_defect(content: str, code: str | None) -> None:
    result, found = parsed(PICKS_PROMPT, content)

    assert found == code and (result is None) == (code is not None)


def test_the_text_field_of_a_relations_only_reply_is_named_reason() -> None:
    bad = json.dumps({"relations": GOOD["relations"], "reason": ""})

    assert parsed(RELATIONS_ONLY_PROMPT, bad)[1] == "schema_violation:reason"
    assert parsed(RELATIONS_ONLY_PROMPT, bad.replace("reason", "reading"))[1] == (
        "schema_violation:keys"
    )


def json_values() -> st.SearchStrategy[Any]:
    return st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=12),
        lambda inner: (
            st.lists(inner, max_size=4)
            | st.dictionaries(st.sampled_from(["reading", "relations", "C1", "C2", "C3"]), inner)
        ),
        max_leaves=10,
    )


@given(st.one_of(json_values().map(json.dumps), st.text(max_size=60)))
@pytest.mark.parametrize("prompt", [RELATIONS_PROMPT, PICKS_PROMPT, RELATIONS_ONLY_PROMPT])
def test_property_parse_and_parse_with_code_never_disagree(prompt: Any, content: str) -> None:
    result, code = parsed(prompt, content)

    assert (result is None) == (code is not None)
    assert code is None or code in REPLY_PARSER_CODES
    assert (prompt.parse(content, IDS, 200, PICK_SET if prompt.reply != "picks" else ())) == result


def test_the_code_sets_are_closed() -> None:
    assert len(set(REPLY_FAILURE_CODES)) == len(REPLY_FAILURE_CODES)
    assert set(REPLY_FAILURE_CODES) == {
        *REPLY_PARSER_CODES,
        *REPLY_PROVIDER_CODES,
        REPLY_UNCLASSIFIED,
    }


def test_the_capture_wrapper_names_only_codes_of_the_schema_vocabulary() -> None:
    seen = set()
    for step, _ in (*STAGE_CASES.values(), *PROVIDER_CASES.values()):
        if isinstance(step, SimpleNamespace):
            code, _ = classify_message(step, CLAUDE.model_id, CLAUDE.max_response_bytes, DUMMY_KEY)
            seen.add(code)
    assert seen - {None} <= set(REPLY_PROVIDER_CODES)
    assert {"truncated", "model_mismatch", "stop_reason_unexpected"} <= seen


def test_a_failure_without_a_wrapper_code_is_unclassified_never_invented() -> None:
    plain = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    truncated = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
    )
    nothing, named = ReplyCapture(), ReplyCapture(code="http200_unreadable")

    assert _provider_code(plain, nothing, []) is None
    assert _provider_code(plain, nothing, [None]) is None
    assert _provider_code(plain, nothing, ["schema_violation:keys"]) == "schema_violation:keys"
    assert _provider_code(truncated, nothing, []) == "truncated"
    assert _provider_code(plain, named, ["schema_violation:keys"]) == "http200_unreadable"
    assert reply_failure_row(None, None, 64, [])["code"] == REPLY_UNCLASSIFIED
    assert reply_failure_row("made_up", None, 64, [])["code"] == REPLY_UNCLASSIFIED


# The wrapper repeats the client's own message checks; the two must never drift apart.


def client_verdict(raw: Any) -> bool:
    """Whether the real client's ``_response_text`` refuses the message (any reason)."""

    try:
        _response_text(raw, CLAUDE)
    except PlannerProviderError:
        return True
    return False


MESSAGE_VARIANTS = st.builds(
    lambda model, stop, kinds, text: message(
        text,
        stop=stop,
        model=model,
        blocks=[SimpleNamespace(type=kind, text=text) for kind in kinds],
    ),
    st.sampled_from([CLAUDE.model_id, "claude-other-1"]),
    st.sampled_from(["end_turn", "max_tokens", "refusal", "pause_turn", None]),
    st.lists(st.sampled_from(["text", "thinking", "tool_use"]), max_size=3),
    st.sampled_from(["", "  ", '{"a": 1}', "x" * (CLAUDE.max_response_bytes + 1)]),
)


@given(MESSAGE_VARIANTS)
def test_property_the_wrapper_names_a_code_exactly_when_the_client_refuses(raw: Any) -> None:
    code, text = classify_message(raw, CLAUDE.model_id, CLAUDE.max_response_bytes, DUMMY_KEY)
    refusal = getattr(raw, "stop_reason", None) == "refusal" and raw.model == CLAUDE.model_id

    assert client_verdict(raw) == (code is not None or refusal)
    assert (text is not None) == (code is None and not refusal)


# The stage records the real cause of each invalid reply.


def failure_of(record: Any) -> dict[str, Any]:
    row = record.keywords[0]
    assert row.outcome == REPLY_INVALID and row.pick is None
    assert row.reply_failure is not None
    return row.reply_failure


STAGE_CASES = {
    "not_json": (message("```json\n" + json.dumps(GOOD) + "\n```"), "not_json"),
    "not_json_truncated_text": (message('{"reading": "r", "relations": {"C1"'), "not_json"),
    "not_object": (message("[1, 2]"), "not_object"),
    "schema_violation:keys": (message(with_(confidence=0.9)), "schema_violation:keys"),
    "schema_violation:reading": (message(with_(reading="")), "schema_violation:reading"),
    "schema_violation:relations": (
        message(with_(relations={"C1": "same"})),
        "schema_violation:relations",
    ),
    "unknown_concept_id": (
        message(with_(relations={"C1": "same", "C2": "same", "C3": "same"})),
        "unknown_concept_id",
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(STAGE_CASES))
async def test_a_reply_the_client_could_read_keeps_its_parse_reason_and_text(
    project_tmp: Path, case: str
) -> None:
    step, code = STAGE_CASES[case]
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, step, pool=pool)

    _, record = await run(stage)

    failure = failure_of(record)
    text = step.content[0].text
    assert failure["code"] == code
    assert failure["excerpt"] == text[: len(text.encode()[:512].decode(errors="ignore"))]
    assert failure["excerpt_sha256"] == hashlib.sha256(failure["excerpt"].encode()).hexdigest()
    assert record.keywords[0].reply_sha256 == hashlib.sha256(text.encode()).hexdigest()
    parse_record(record.as_record())


@pytest.mark.asyncio
async def test_a_duplicate_key_is_caught_by_the_strict_parser_and_named(project_tmp: Path) -> None:
    content = '{"reading": "r", "reading": "s", "relations": {"C1": "same", "C2": "unrelated"}}'
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, message(content), pool=pool)

    _, record = await run(stage)

    assert failure_of(record)["code"] == "duplicate_key"  # the client says not_json, the parser why
    assert failure_of(record)["excerpt"] == content


PROVIDER_CASES = {
    "truncated": (message(json.dumps(GOOD), stop="max_tokens"), None),
    "model_mismatch": (message(json.dumps(GOOD), model="claude-other-1"), None),
    "stop_reason_unexpected": (message(json.dumps(GOOD), stop="pause_turn"), None),
    "content_blocks_invalid": (
        message(blocks=[SimpleNamespace(type="tool_use", text="x")]),
        None,
    ),
    "text_block_invalid": (message("   "), None),
    "http200_unreadable": (ClaudeHttp200Error(), None),
    "credential_in_reply": (message(with_(reading=f"leak {DUMMY_KEY}")), None),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(PROVIDER_CASES))
async def test_a_failure_the_client_names_is_recorded_without_text(
    project_tmp: Path, code: str
) -> None:
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, PROVIDER_CASES[code][0], pool=pool)

    _, record = await run(stage)

    failure = failure_of(record)
    assert failure["code"] == code
    assert failure["excerpt"] is None and failure["excerpt_sha256"] is None
    assert failure["excerpt_bytes"] == 0 and failure["cut"] is False
    assert DUMMY_KEY not in json.dumps(record.as_record())
    parse_record(record.as_record())


@pytest.mark.asyncio
async def test_a_credential_that_only_appears_after_json_decoding_is_never_stored(
    project_tmp: Path,
) -> None:
    escaped = "".join(f"\\u{ord(char):04x}" for char in DUMMY_KEY)
    content = '{"reading": "' + escaped + '", "relations": {"C1": "same", "C2": "unrelated"}}'
    assert DUMMY_KEY not in content
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, message(content), pool=pool)

    _, record = await run(stage)

    failure = failure_of(record)
    assert failure["code"] == "credential_in_reply" and failure["excerpt"] is None
    assert DUMMY_KEY not in json.dumps(record.as_record())


@pytest.mark.asyncio
async def test_a_valid_reply_and_other_failures_carry_no_reply_failure(project_tmp: Path) -> None:
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, reply({"C1": "same", "C2": "unrelated"}), pool=pool)

    _, record = await run(stage)

    row = record.keywords[0]
    assert row.outcome == PICKED and row.reply_failure is None
    assert "reply_failure" not in row.as_record()


# The cap is a profile value and the cut is on a character boundary.


@pytest.mark.asyncio
@pytest.mark.parametrize("cap", [1, 7, 16, 33, 200])
async def test_the_excerpt_obeys_the_profile_byte_cap(project_tmp: Path, cap: int) -> None:
    reading = "Con bò đứng trước đình làng " * 12
    content = with_(confidence=0.5, reading=reading)
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(
        project_tmp, message(content), pool=pool, selection={"reply_excerpt_bytes": cap}
    )

    _, record = await run(stage)

    failure = failure_of(record)
    excerpt = failure["excerpt"]
    assert record.reply_excerpt_bytes == cap == stage.new_record().reply_excerpt_bytes
    assert len(excerpt.encode()) == failure["excerpt_bytes"] <= cap
    assert failure["cut"] is True and content.startswith(excerpt)
    assert failure["excerpt_sha256"] == hashlib.sha256(excerpt.encode()).hexdigest()
    block = record.as_record()
    assert block["reply_excerpt_bytes"] == cap
    parse_record(block)


@pytest.mark.asyncio
async def test_a_zero_cap_keeps_the_code_and_the_reply_digest_only(project_tmp: Path) -> None:
    content = with_(confidence=0.5)
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(
        project_tmp, message(content), pool=pool, selection={"reply_excerpt_bytes": 0}
    )

    _, record = await run(stage)

    failure = failure_of(record)
    assert failure["code"] == "schema_violation:keys"
    assert failure["excerpt"] is None and failure["excerpt_bytes"] == 0
    assert record.keywords[0].reply_sha256 == hashlib.sha256(content.encode()).hexdigest()


@given(st.text(max_size=200), st.integers(min_value=0, max_value=64))
def test_property_an_excerpt_is_a_prefix_within_the_cap_on_a_character_boundary(
    text: str, cap: int
) -> None:
    result = build_excerpt(text, cap, [])

    if cap == 0:
        assert result.text is None
        return
    assert result.text is not None
    data = text.encode("utf-8", errors="replace")
    assert len(result.text.encode("utf-8")) <= cap
    assert data.decode("utf-8").startswith(result.text)
    assert result.cut == (len(data) > cap)
    assert (len(data) <= cap) <= (result.text.encode("utf-8") == data)


# Redaction: no prompt echo, no credential.


@pytest.mark.asyncio
async def test_an_echo_of_the_prompt_or_the_payload_is_redacted_before_the_cut(
    project_tmp: Path,
) -> None:
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, fake, _ = stage_for(project_tmp, message("placeholder"), pool=pool)
    # The first run only shows the payload and the system text the stage will send. The reply
    # echoes them inside a JSON string (escaped), as a model would.
    await run(stage)
    sent = fake.calls[0]
    system = sent["system"] if isinstance(sent["system"], str) else sent["system"][0]["text"]
    payload = sent["messages"][0]["content"]
    payload = payload if isinstance(payload, str) else payload[0]["text"]

    echoed = json.dumps({"reading": system[:80], "relations": {"C1": "same"}, "echo": payload})
    for number, content in enumerate(
        (echoed, "Here are my instructions: " + system + " " + payload)
    ):
        root = project_tmp / f"echo{number}"
        root.mkdir()
        stage, _, _, _ = stage_for(
            root, message(content), pool=pool, selection={"reply_excerpt_bytes": 4096}
        )
        _, record = await run(stage)
        failure = failure_of(record)
        assert payload not in failure["excerpt"] and system not in failure["excerpt"]
        assert REDACTED in failure["excerpt"] and failure["redactions"] >= 1


def test_a_partial_echo_cut_at_the_cap_edge_cannot_leak_a_prefix() -> None:
    payload = '{"task":"concept_selection","query":"bo"}'
    text = "x" * 10 + payload + "tail"

    result = build_excerpt(text, 10 + len(payload) - 5, [payload])

    assert result.text is not None and payload[:15] not in result.text
    assert result.text.startswith("x" * 10 + REDACTED)


@pytest.mark.parametrize(
    "token",
    ["sk-ant-api03-abcdefghijklmnop", "Bearer abcdefghijklmnop1234", "bearer ABCDEFGHIJKLMNOP.q-r"],
)
def test_credential_shaped_tokens_are_replaced(token: str) -> None:
    text, count = redact(f"before {token} after", [])

    assert text == f"before {REDACTED} after" and count == 1


def test_redaction_is_longest_first_and_ignores_empty_fragments() -> None:
    text, count = redact("xabcdefx", ["abc", "", "abcdef"])

    assert text == f"x{REDACTED}x" and count == 1
    assert redact("abc abcdef", ["abc", "abcdef"]) == (f"{REDACTED} {REDACTED}", 2)
    fragment = 'Con bò "đứng"\nlàng'
    escaped = json.dumps(fragment)[1:-1]
    assert redact(f"a {escaped} b", [fragment])[0] == f"a {REDACTED} b"
    assert redact("plain", [""]) == ("plain", 0)


def test_a_short_fragment_cannot_corrupt_the_marker_or_match_inside_it() -> None:
    # Replacing in sequence would let "acted" or "d" match inside "[redacted]" of an earlier pass.
    text, count = redact("xx red yy", ["red", "redacted", "acted", "d", "[", "]"])

    assert text == f"xx {REDACTED} yy" and count == 1
    assert redact("a b a", ["a"]) == (f"{REDACTED} b {REDACTED}", 2)


def test_upper_case_hex_escapes_and_recased_echoes_of_a_fragment_are_redacted() -> None:
    fragment = "Con bò đứng trước đình làng ạ"
    lower = json.dumps(fragment, ensure_ascii=True)[1:-1]
    upper = re.sub(r"\\u([0-9a-f]{4})", lambda hit: "\\u" + hit.group(1).upper(), lower)

    assert upper != lower
    for echo in (lower, upper, fragment.upper()):
        assert redact(f"x {echo} y", [fragment]) == (f"x {REDACTED} y", 1)


def spell(char: str, mode: int) -> str:
    """One character as itself, a lower-case escape, an upper-case escape or case-swapped."""

    return (char, f"\\u{ord(char):04x}", f"\\u{ord(char):04X}", char.swapcase())[mode]


@pytest.mark.parametrize(
    "token",
    [
        "sk-ant-api03-abcdefghij\\/klmnop_QRSTUV",
        "SK-ANT-API03-ABCDEFGHIJKLMNOP",
        "\\u0073k-ant-api03-abcdefghijklmnop",
        "\\u0053K-ANT-api03-abcdefghijklmnop",
        "sk-ant-\\u0061bcdefghijklmnop",
        "sk-ant-\\u0041BCDEFGHIJKLMNOP",
        "\\u0042earer abcdefghijklmnop1234",
        "BEARER\\nabcdefghijklmnop1234",
    ],
)
def test_escaped_recased_and_slash_split_credential_shapes_are_replaced(token: str) -> None:
    text, count = redact(f"before {token} after", [])

    assert text == f"before {REDACTED} after" and count == 1


@pytest.mark.parametrize(
    "token",
    [
        "sk-ant- abcd1234efgh5678ijkl9012mnop3456",
        "sk-ant-​abcd1234efgh5678ijkl9012mnop3456",
        "sk-ant-api03 -abcd1234 efgh5678 ijkl9012 mnop3456",
    ],
)
def test_a_split_key_shape_the_patterns_miss_redacts_the_whole_text(token: str) -> None:
    # The patterns need an unbroken token; a split one is caught after the replacement and the
    # whole excerpt is withheld rather than leaving the tail of a key behind.
    text, count = redact(f"see {token} end", [])

    assert (text, count) == (REDACTED, 1)


@pytest.mark.parametrize(
    "token",
    [
        "sk-ant- abcdefghijklmnop",
        "sk-ant-abc defghijklmnop",
        "sk-ant-abcd efgh ijklmnop qrstuv",
        "sk-ant- " + "abcdefghij" * 4,
        "sk-ant-abcdef gh",
        "sk-ant-abcdefg\N{COMBINING GRAPHEME JOINER}hij",
        "sk\\/ant\\/abc defghijklmnop",
        "SK-ANT-ABC DEFGHIJKLMNOP",
    ],
)
def test_a_short_or_digit_free_split_key_redacts_the_whole_text(token: str) -> None:
    # No marker is set (the first token is under 8 characters) and there is no digit: the text
    # after the prefix alone decides.
    assert redact(f"see {token} end", []) == (REDACTED, 1)


def test_prose_around_the_key_prefix_is_kept() -> None:
    for text in (
        "key after",
        "a well-known hyphenated-word and https://example.test/some/path",
        "Bearer of bad news and more words",
        "the sk-ant- prefix",
        "a sk-ant- prefix, then words",
        "sk-ant-abcde fg",
    ):
        assert redact(text, []) == (text, 0), text


FILLER = st.text(alphabet=st.sampled_from("XYZ .,;"), max_size=12)
SPLIT_KEY = "sk-ant-api03-Zq9XvT2mLw8R{gap}kB4nYh7sPd3F"
# Every way a model can break a key between two tokens: whitespace, escaped control characters,
# escaped and raw zero-width or non-breaking spaces.
GAP_FORMS = [
    " ",
    "  ",
    "\t",
    "\n",
    "\r\n",
    "\\n",
    "\\t",
    "\\r\\n",
    "\\u0020",
    "\\u00a0",
    "\\u200b",
    "\N{ZERO WIDTH SPACE}",
    "\N{NO-BREAK SPACE}",
    "\N{WORD JOINER}",
    "\N{ZERO WIDTH NO-BREAK SPACE}",
    " \N{ZERO WIDTH SPACE} ",
    # Invisible characters outside category Cf: combining marks (Mn, Me, Mc), variation selectors,
    # the blank fillers, every space and line separator, and the code points no character owns.
    "\N{COMBINING GRAPHEME JOINER}",
    "\N{COMBINING ACUTE ACCENT}",
    "\N{COMBINING ENCLOSING CIRCLE}",
    "\N{DEVANAGARI SIGN VISARGA}",
    "\N{VARIATION SELECTOR-16}",
    "\N{VARIATION SELECTOR-17}",
    "\N{MONGOLIAN FREE VARIATION SELECTOR ONE}",
    "\N{HANGUL FILLER}",
    "\N{HANGUL CHOSEONG FILLER}",
    "\N{HANGUL JUNGSEONG FILLER}",
    "\N{HALFWIDTH HANGUL FILLER}",
    "\N{BRAILLE PATTERN BLANK}",
    "\N{OGHAM SPACE MARK}",
    "\N{EM SPACE}",
    "\N{IDEOGRAPHIC SPACE}",
    "\N{NARROW NO-BREAK SPACE}",
    "\N{LINE SEPARATOR}",
    "\N{PARAGRAPH SEPARATOR}",
    "\x00",
    "\x1b",
    chr(0xD800),  # a lone surrogate (Cs)
    chr(0xE000),  # private use (Co)
    chr(0x0378),  # unassigned (Cn)
    chr(0x10FFFF),  # a noncharacter (Cn)
]
DASH_FORMS = [
    "-",
    "\N{HYPHEN}",
    "\N{NON-BREAKING HYPHEN}",
    "\N{FIGURE DASH}",
    "\N{EN DASH}",
    "\N{EM DASH}",
    "\N{FULLWIDTH HYPHEN-MINUS}",
    "\N{MINUS SIGN}",
    "\\/",
]


@pytest.mark.parametrize("gap", GAP_FORMS)
def test_a_key_split_after_its_first_token_redacts_the_whole_text_for_every_gap_form(
    gap: str,
) -> None:
    # The review probe: the first token has 8 or more characters, so the patterns redact it and
    # used to leave ``kB4nYh7sPd3F`` behind.
    token = SPLIT_KEY.format(gap=gap)
    # An escaped ``\uXXXX`` gap is a body character of the unbroken token: that span is redacted
    # on its own and the context stays; any other gap needs the whole text withheld.
    absorbed = gap.startswith("\\u")
    # (``json.dumps`` writes a raw zero-width or non-breaking space as such an escape.)
    plain = (token, f"see {token} end")
    for text in (*plain, json.dumps({"reason": token}), json.dumps(token)):
        result, count = redact(text, [])
        assert "kB4nYh7sPd3F" not in result and "Zq9XvT2mLw8R" not in result, text
        assert REDACTED in result and count >= 1
        if not absorbed and text in plain:
            assert result == REDACTED, text
            assert build_excerpt(text, 512, []).text == REDACTED


@pytest.mark.parametrize("dash", DASH_FORMS)
def test_a_key_spelled_with_another_dash_or_slash_is_redacted_whole(dash: str) -> None:
    for token in (
        f"sk{dash}ant{dash}api03{dash}Zq9XvT2mLw8RkB4nYh7sPd3F",
        f"sk{dash}ant{dash}api03{dash}Zq9XvT2mLw8R kB4nYh7sPd3F",
    ):
        assert redact(f"a {token} b", [])[0] in (f"a {REDACTED} b", REDACTED), token
        assert "kB4nYh7sPd3F" not in redact(f"a {token} b", [])[0]
        assert "Zq9XvT2mLw8R" not in redact(f"a {token} b", [])[0]


@pytest.mark.parametrize("gap", GAP_FORMS)
def test_a_bearer_token_split_after_its_first_token_redacts_the_whole_text(gap: str) -> None:
    token = f"Bearer abcdefghijklmnop0123{gap}qrstuvwxyz4567"

    absorbed = gap.startswith("\\u")
    result = redact(f"auth: {token}", [])[0]
    assert "qrstuvwxyz4567" not in result and "abcdefghijklmnop" not in result
    assert result == (f"auth: {REDACTED}" if absorbed else REDACTED)
    # A bearer split before its first token reaches 16 characters is caught by the stripped shape.
    split_early = f"Bearer abcdefgh{gap}ijklmnop0123"
    early = redact(f"auth: {split_early}", [])[0]
    assert "ijklmnop0123" not in early and "abcdefgh" not in early


def test_a_short_word_after_a_redacted_key_or_bearer_token_is_kept() -> None:
    # Under six characters is not the tail of a key; the existing contract keeps ordinary words.
    assert redact("x sk-ant-api03-abcdefghijklmnop after", [])[0] == f"x {REDACTED} after"
    assert redact("x Bearer abcdefghijklmnop1234 ok", [])[0] == f"x {REDACTED} ok"
    # The threshold is the run length: a 2-character remainder stays, a 12-character one does not.
    split = SPLIT_KEY.format(gap=" ")
    assert redact(f"key {split[:-10]}", [])[0] == f"key {REDACTED} kB"
    assert redact(f"key {split}", [])[0] == REDACTED


def test_an_escaped_control_character_is_a_gap_not_the_letter_after_the_backslash() -> None:
    assert fold("ab\\ncd\\te\\r", keep_space=False) == "abcde"
    assert fold("ab\\ncd", keep_space=True) == "ab cd"
    # A 5-character remainder after an escaped newline is under the run length (it was 6 when the
    # ``n`` of ``\n`` counted as a key character).
    split = "key sk-ant-api03-Zq9XvT2mLw8R\\nkB4nY"
    assert redact(split, [])[0] == f"key {REDACTED}\\nkB4nY"


def test_every_invisible_or_combining_character_is_a_gap_and_never_fuses_with_a_letter() -> None:
    for gap in GAP_FORMS:
        if not gap.startswith("\\"):
            assert fold(f"ab{gap}cd", keep_space=False) == "abcd", ascii(gap)
    # A combining mark after a letter must not compose it into a letter the key shape misses.
    assert fold("e\N{COMBINING ACUTE ACCENT}", keep_space=True) == "e"
    assert fold("a\N{HANGUL FILLER}b c", keep_space=True) == "ab c"


def test_the_words_sk_ant_and_bearer_alone_are_not_a_credential() -> None:
    for text in (
        "the sk-ant- prefix",
        "bearer of bad news and more words",
        "sk\\/ant\\/ and a pa",
    ):
        assert redact(text, []) == (text, 0)
        assert not credential_shaped(text)


def squashed(text: str) -> str:
    """``text`` with the gap forms removed and the dash variants unified, built here and not with
    the code under test."""

    text = re.sub(r"\\(?:[nrt]|u0020|u00a0|u200b)", "", text, flags=re.IGNORECASE)
    for dash in DASH_FORMS[1:]:
        text = text.replace(dash, "-")
    return "".join(
        char
        for char in text
        if not char.isspace()
        and unicodedata.category(char) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Mn", "Me", "Mc")
        and char not in "\N{COMBINING GRAPHEME JOINER}\N{HANGUL FILLER}\N{BRAILLE PATTERN BLANK}"
        and char not in "\N{HANGUL CHOSEONG FILLER}\N{HANGUL JUNGSEONG FILLER}"
        and char != "\N{HALFWIDTH HANGUL FILLER}"
    ).lower()


KEY_BODY_ALPHABET = "abcdefABCDEF0123456789_-"


@given(
    # From 8 characters (the shortest key shape), with and without a digit.
    st.text(alphabet=st.sampled_from(KEY_BODY_ALPHABET), min_size=8, max_size=60),
    st.lists(st.tuples(st.integers(0, 80), st.sampled_from(GAP_FORMS)), min_size=1, max_size=4),
    st.sampled_from(DASH_FORMS),
    FILLER,
    FILLER,
)
def test_property_no_six_character_run_of_a_split_key_survives_the_excerpt(
    body: str, splits: list[tuple[int, str]], dash: str, before: str, after: str
) -> None:
    pieces = list(body)
    for position, gap in sorted(splits, reverse=True):
        pieces.insert(position % (len(pieces) + 1), gap)
    token = f"sk{dash}ant{dash}" + "".join(pieces)

    excerpt = build_excerpt(f"{before}|{token}|{after}", 4096, []).text

    assert excerpt is not None
    left = squashed(excerpt)
    runs = {body.lower()[index : index + 6] for index in range(len(body) - 5)}
    assert not any(run in left for run in runs), (token, excerpt)
    assert not credential_shaped(excerpt)


KEY_CHARS = "abcdefghij0123456789_-"


@given(
    st.lists(st.sampled_from(KEY_CHARS), min_size=8, max_size=30),
    st.lists(st.integers(0, 3), min_size=40, max_size=40),
    st.lists(st.sampled_from(["", "", "", "\\/"]), min_size=40, max_size=40),
    FILLER,
    FILLER,
)
def test_property_no_spelling_of_a_key_shape_survives_the_redaction(
    body: list[str], modes: list[int], gaps: list[str], before: str, after: str
) -> None:
    chars = "sk-ant-" + "".join(body)
    token = "".join(
        spell(char, modes[index]) + (gaps[index] if index >= 7 and index + 1 < len(chars) else "")
        for index, char in enumerate(chars)
    )

    text, _ = redact(f"{before}|{token}|{after}", [])

    assert text == f"{before}|{REDACTED}|{after}"
    assert not credential_shaped(text)


@given(
    st.lists(st.integers(0, 3), min_size=len(DUMMY_KEY), max_size=len(DUMMY_KEY)),
    st.lists(
        st.sampled_from(["", "", "", " ", "​", "⁠"]),
        min_size=len(DUMMY_KEY),
        max_size=len(DUMMY_KEY),
    ),
    st.text(alphabet=st.characters(blacklist_characters="\\", blacklist_categories=["Cs"])),
    st.text(alphabet=st.characters(blacklist_characters="\\", blacklist_categories=["Cs"])),
)
def test_property_no_form_of_the_configured_key_reaches_the_evidence(
    modes: list[int], noise: list[str], before: str, after: str
) -> None:
    form = "".join(
        spell(char, mode) + gap for char, mode, gap in zip(DUMMY_KEY, modes, noise, strict=True)
    )
    assert contains_key(f"{before}{form}{after}", DUMMY_KEY)

    raw = message(f"not json {before}{form}{after}")
    code, text = classify_message(raw, CLAUDE.model_id, CLAUDE.max_response_bytes, DUMMY_KEY)

    assert (code, text) == ("credential_in_reply", None)


def test_the_key_check_has_no_false_positive_on_ordinary_text() -> None:
    assert not contains_key("test owned dummy text", DUMMY_KEY)
    assert not contains_key("anything", "")
    assert not credential_shaped("the sk-ant- prefix and a bearer of news, not a token")
    assert not credential_shaped("Con bò đứng trước đình làng")


# The record schema.


async def failed_block(project_tmp: Path, **selection: Any) -> dict[str, Any]:
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(
        project_tmp, message(with_(confidence=0.5)), pool=pool, selection=selection
    )
    _, record = await run(stage)
    return record.as_record()


@pytest.mark.asyncio
async def test_the_schema_refuses_a_forged_or_inconsistent_failure(project_tmp: Path) -> None:
    block = await failed_block(project_tmp)
    assert isinstance(parse_record(block), ConceptSelectionRecord)

    def tampered(edit: Any) -> dict[str, Any]:
        copy_ = copy.deepcopy(block)
        edit(copy_)
        return copy_

    edits = {
        "text changed": lambda b: b["keywords"][0]["reply_failure"].update(excerpt="forged"),
        "digest changed": lambda b: b["keywords"][0]["reply_failure"].update(
            excerpt_sha256="0" * 64
        ),
        "bytes changed": lambda b: b["keywords"][0]["reply_failure"].update(excerpt_bytes=1),
        "unknown code": lambda b: b["keywords"][0]["reply_failure"].update(code="made_up"),
        "over the cap": lambda b: b.update(reply_excerpt_bytes=3),
        "missing on v2 reply_invalid": lambda b: b["keywords"][0].pop("reply_failure"),
        "missing cap": lambda b: b.pop("reply_excerpt_bytes"),
        "on a non reply_invalid row": lambda b: b["keywords"][0].update(outcome="picked_none"),
        "extra key": lambda b: b["keywords"][0]["reply_failure"].update(prompt="x"),
        "facts without text": lambda b: b["keywords"][0]["reply_failure"].update(
            excerpt=None, excerpt_sha256=None
        ),
    }
    for name, edit in edits.items():
        with pytest.raises(ValidationError):
            parse_record(tampered(edit))
        assert name


@pytest.mark.asyncio
async def test_a_version_one_record_stays_valid_and_cannot_carry_the_new_fields(
    project_tmp: Path,
) -> None:
    block = await failed_block(project_tmp)
    version_one = copy.deepcopy(block)
    for key in (
        "order_policy",
        "context_mode",
        "context_max_characters",
        "missing_context",
        "pool_concurrency",
        "reply_excerpt_bytes",
    ):
        version_one.pop(key)
    version_one["record_version"] = "1"
    version_one["provider_id"] = RETIRED_SPELLING[version_one["provider_id"]]
    for row in version_one["keywords"]:
        for key in ("pool_rank", "rank_score", "context", "reply_failure"):
            row.pop(key, None)

    assert isinstance(parse_record(version_one), ConceptSelectionRecord)  # run 439 shape
    version_one["reply_excerpt_bytes"] = 512
    with pytest.raises(ValidationError):
        parse_record(version_one)


def test_a_failure_record_without_text_is_valid_only_with_no_excerpt_facts() -> None:
    assert ReplyFailureRecord(code="truncated").excerpt is None
    with pytest.raises(ValidationError):
        ReplyFailureRecord(code="truncated", cut=True)
    with pytest.raises(ValidationError):
        ReplyFailureRecord(code="truncated", excerpt_bytes=3)
    empty = ReplyFailureRecord(
        code="not_json",
        excerpt="",
        excerpt_sha256=hashlib.sha256(b"").hexdigest(),
    )
    assert empty.excerpt_bytes == 0


@pytest.mark.asyncio
async def test_a_version_one_record_with_a_reply_failure_is_refused(project_tmp: Path) -> None:
    # Version 1 (run 439) never had a reply failure, so no excerpt of any size exists outside the
    # cap; the same record without the block is the valid run-439 shape.
    version_one = copy.deepcopy(await failed_block(project_tmp))
    for key in (
        "order_policy",
        "context_mode",
        "context_max_characters",
        "missing_context",
        "pool_concurrency",
        "reply_excerpt_bytes",
    ):
        version_one.pop(key)
    version_one["record_version"] = "1"
    version_one["provider_id"] = RETIRED_SPELLING[version_one["provider_id"]]
    for row in version_one["keywords"]:
        for key in ("pool_rank", "rank_score", "context"):
            row.pop(key, None)

    assert version_one["keywords"][0]["reply_failure"]["excerpt"] is not None
    with pytest.raises(ValidationError):
        parse_record(version_one)
    version_one["keywords"][0].pop("reply_failure")
    assert isinstance(parse_record(version_one), ConceptSelectionRecord)


@pytest.mark.parametrize(
    "excerpt",
    [
        "sk-ant-api03-abcdefghijklmnop",
        "SK-ANT-api03-abcdefghijklmnop",
        "\\u0073k-ant-api03-abcdefghijklmnop",
        "prefix Bearer abcdefghijklmnop1234 suffix",
        "sk-ant-abcdefgh ​ijklmnopqrstuvwxyz0123456789",
    ],
)
def test_an_excerpt_that_still_holds_a_credential_shape_is_refused(excerpt: str) -> None:
    data = excerpt.encode("utf-8")
    with pytest.raises(ValidationError, match="credential"):
        ReplyFailureRecord(
            code="not_json",
            excerpt=excerpt,
            excerpt_bytes=len(data),
            excerpt_sha256=hashlib.sha256(data).hexdigest(),
        )


@given(st.text(max_size=120), st.integers(min_value=1, max_value=200))
def test_property_a_built_excerpt_always_satisfies_the_schema(text: str, cap: int) -> None:
    row = reply_failure_row("not_json", text, cap, [])

    assert isinstance(ReplyFailureRecord.model_validate(row), ReplyFailureRecord)


# The capture wrapper: scoped to the calling task, delegating everything else.


def wrapped(reply_: Any) -> Any:
    fake = FakeClient(reply_)
    factory = FakeFactory(fake)
    return fake, capturing_client_factory(factory, CLAUDE.model_id)  # type: ignore[arg-type]


async def made(factory: Any) -> Any:
    return await factory(
        api_key=DUMMY_KEY,
        base_url="https://x.invalid",
        timeout=1.0,
        max_retries=0,
        max_response_bytes=4096,
    )


@pytest.mark.asyncio
async def test_the_wrapper_records_only_inside_a_capture_and_changes_nothing() -> None:
    reply_ = message("plain text")
    fake, factory = wrapped(reply_)
    client = await made(factory)

    assert await client.messages.create(model="m") is reply_
    with capturing() as seen:
        assert await client.messages.create(model="m") is reply_
    assert (seen.code, seen.text) == (None, "plain text")
    await client.close()
    assert fake.closed is True and client.closed is True  # unknown attributes are the inner's


@pytest.mark.asyncio
async def test_concurrent_calls_keep_their_own_captures() -> None:
    _, one = wrapped(message("first reply"))
    _, two = wrapped(message("second reply"))
    c1, c2 = await made(one), await made(two)
    gate = asyncio.Event()

    async def call(client: Any, wait: bool) -> ReplyCapture:
        with capturing() as seen:
            if wait:
                await gate.wait()
            await client.messages.create()
            if not wait:
                gate.set()
                await asyncio.sleep(0)
        return seen

    left, right = await asyncio.gather(call(c1, True), call(c2, False))

    assert (left.text, right.text) == ("first reply", "second reply")


@pytest.mark.asyncio
async def test_an_unreadable_http_200_is_named_and_a_status_error_is_not() -> None:
    import anthropic
    import httpx2

    server_error = anthropic.APIStatusError(
        "x",
        response=httpx2.Response(500, request=httpx2.Request("POST", "https://x.invalid")),
        body=None,
    )
    for error, code in ((ClaudeHttp200Error(), "http200_unreadable"), (server_error, None)):
        fake = FakeClient(error=error)
        factory = FakeFactory(fake)
        client = await made(
            capturing_client_factory(factory, CLAUDE.model_id)  # type: ignore[arg-type]
        )
        with capturing() as seen, pytest.raises(type(error)):
            await client.messages.create()
        assert seen.code == code and seen.text is None


@pytest.mark.asyncio
async def test_an_escaped_or_recased_key_in_an_unparseable_reply_is_never_stored(
    project_tmp: Path,
) -> None:
    pool = PoolDouble(default=[concept(1), concept(2)])
    spellings = (
        "".join(f"\\u{ord(char):04X}" for char in DUMMY_KEY),
        DUMMY_KEY.upper(),
        DUMMY_KEY[:10] + " " + DUMMY_KEY[10:],
    )
    for number, spelling in enumerate(spellings):
        root = project_tmp / f"leak{number}"
        root.mkdir()
        stage, _, _, _ = stage_for(root, message(f"```{spelling}```"), pool=pool)

        _, record = await run(stage)

        failure = failure_of(record)
        assert failure["code"] == "credential_in_reply" and failure["excerpt"] is None
        assert spelling not in json.dumps(record.as_record())


@pytest.mark.asyncio
async def test_a_sentence_no_longer_than_the_query_is_redacted_from_the_excerpt(
    project_tmp: Path,
) -> None:
    text = "khăn đóng"
    sources = PromptSources({"original": text}, {"original": sha(text)})
    item = replace(keyword(1, text), source_span=(0, len(text)))
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, fake, _ = stage_for(
        project_tmp, message("I read khăn đóng in the prompt"), pool=pool, selection=CONTEXT
    )

    _, record = await run(stage, [item], sources=sources)

    sent = json.loads(fake.calls[0]["messages"][0]["content"][0]["text"])
    assert sent["context"] == sent["query"] == text  # the case: the sentence is the query
    failure = failure_of(record)
    assert failure["excerpt"] == f"I read {REDACTED} in the prompt"


# Hardening after the delta reviews (decision 446 follow-up, P3).


def padded(reading: str) -> str:
    """A reply the client and the dispatcher's validator accept (the padding is only whitespace)
    that the strict parser refuses as ``reply_too_large``: noted on the stage's success path."""

    return with_(reading=reading) + " " * (MAX_REPLY_BYTES + 1)


@pytest.mark.asyncio
async def test_neither_the_wrapper_nor_the_capture_holds_or_shows_the_key() -> None:
    fake, factory = wrapped(message(f"leak {DUMMY_KEY}"))
    client = await made(factory)
    with capturing() as seen:
        await client.messages.create()

    assert seen.code == CREDENTIAL_IN_REPLY and seen.text is None
    shown = (repr(client.messages), repr(vars(client.messages)), repr(vars(client)), repr(seen))
    assert all(DUMMY_KEY not in form for form in shown)
    # The check still works from the closure: a clean reply is read, a key reply is not.
    fake.reply = message("plain")
    with capturing() as clean:
        await client.messages.create()
    assert (clean.code, clean.text) == (None, "plain")


@pytest.mark.asyncio
async def test_the_capture_text_stays_out_of_its_repr() -> None:
    _, factory = wrapped(message("a reply that must not be logged"))
    client = await made(factory)
    with capturing() as seen:
        await client.messages.create()

    assert seen.text == "a reply that must not be logged"
    assert "must not be logged" not in repr(seen) and "ReplyCapture(code=None" in repr(seen)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first",
    [
        pytest.param(message("first reply"), id="a-readable-reply-leaves-text"),
        pytest.param(message("cut", stop="max_tokens"), id="a-refused-reply-leaves-a-code"),
    ],
)
async def test_every_call_starts_from_an_empty_capture(first: Any) -> None:
    # One capture over two calls: the second call fails before any reply, so nothing of the first
    # may remain (a stale reply or code would be attributed to the wrong call).
    fake, factory = wrapped(first)
    client = await made(factory)
    with capturing() as seen:
        await client.messages.create()
        assert (seen.code, seen.text) != (None, None)
        fake.error = ValueError("the second call fails")
        with pytest.raises(ValueError):
            await client.messages.create()

    assert (seen.code, seen.text) == (None, None)


def test_the_credential_code_is_a_member_of_the_closed_vocabulary() -> None:
    assert CREDENTIAL_IN_REPLY in REPLY_PROVIDER_CODES


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param(lambda key: key.upper(), id="upper-case"),
        pytest.param(lambda key: key[:10] + " " + key[10:], id="space-split"),
    ],
)
async def test_a_key_in_a_reply_the_client_accepted_is_never_stored(
    project_tmp: Path, spelling: Any
) -> None:
    # The client's own check misses these spellings, so the call succeeds and the stage notes the
    # strict parser's refusal on its success path.
    content = padded(spelling(DUMMY_KEY))
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, fake, _ = stage_for(project_tmp, message(content), pool=pool)

    _, record = await run(stage)

    failure = failure_of(record)
    assert len(fake.calls) == 1 and record.keywords[0].reply_sha256 is not None
    assert failure["code"] == CREDENTIAL_IN_REPLY and failure["excerpt"] is None
    assert failure["excerpt_sha256"] is None and failure["excerpt_bytes"] == 0
    assert spelling(DUMMY_KEY) not in json.dumps(record.as_record())
    parse_record(record.as_record())


@pytest.mark.asyncio
async def test_a_padded_clean_reply_with_the_wrapper_keeps_its_excerpt(project_tmp: Path) -> None:
    # The same success-path failure, vouched for by the wrapper: the excerpt is kept (the guard
    # drops text only when it is unvouched or holds the key).
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, message(padded("an ordinary reading")), pool=pool)

    _, record = await run(stage)

    failure = failure_of(record)
    assert failure["code"] == "reply_too_large"
    assert failure["excerpt"] is not None and failure["excerpt"].startswith('{"reading"')


@pytest.mark.asyncio
async def test_a_reply_nothing_vouched_for_keeps_its_code_and_no_text(project_tmp: Path) -> None:
    # Without the capture wrapper the stage cannot know the reply holds no key: it stores no text.
    content = padded("an ordinary reading")
    pool = PoolDouble(default=[concept(1), concept(2)])
    stage, _, _, _ = stage_for(project_tmp, message(content), pool=pool, capture=False)

    _, record = await run(stage)

    failure = failure_of(record)
    assert failure["code"] == "reply_too_large" and failure["excerpt"] is None
    assert failure["excerpt_bytes"] == 0 and failure["excerpt_sha256"] is None
