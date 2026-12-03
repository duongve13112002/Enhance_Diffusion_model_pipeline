"""R3-Q2-PARSERS (decisions 449, 450, 452; R-261): why the equivalence check refused a reply.

``equivalence_reply_invalid`` and ``equivalence_pairing_invalid`` keep their closed reasons and the
review bundle keeps its bytes; the outcome's ``merged_edit_rewrite`` gains a closed
``reply_failure`` (code plus a redacted, bounded excerpt) that every other record omits. Replies
come from the labelled doubles of ``test_edit_model_check``; nothing here is live evidence of a
model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.merged_vlm_edit import MergedEditRewriteEvidence
from image_correction.merged_vlm_equivalence import (
    EquivalenceReplyError,
    build_equivalence_request,
    parse_equivalence_reply,
    render_equivalence_request,
)
from image_correction.reply_failure_evidence import (
    EQUIVALENCE_FAILURE_CODES,
    EquivalenceReplyFailure,
)
from image_correction.route_a_reply_failure import REDACTED
from tests.unit.edit_model_check_support import ScriptedJudge, ledger_for
from tests.unit.test_edit_model_check import PHO, Run, good, refusal, second

CASES: dict[str, tuple[Any, str, str]] = {
    "not_json": ([good(), "yes"], "equivalence_reply_invalid", "not_json"),
    "empty": ([good(), ""], "equivalence_reply_invalid", "not_json"),
    "oversized": ([good(), "x" * 70_000], "equivalence_reply_invalid", "reply_too_large"),
    "fence": (
        [good(), second(lambda text: f"```json\n{text}\n```")],
        "equivalence_reply_invalid",
        "not_json",
    ),
    "truncated": (
        [good(), second(lambda text: text[:-9])],
        "equivalence_reply_invalid",
        "not_json",
    ),
    "array": ([good(), "[]"], "equivalence_reply_invalid", "not_object"),
    "duplicate_key": (
        [good(), '{"contract_version": "a", "contract_version": "b"}'],
        "equivalence_reply_invalid",
        "duplicate_key",
    ),
    "non_finite": (
        [good(), second(lambda text: text.replace('"yes"', "NaN", 1))],
        "equivalence_reply_invalid",
        "non_finite_number",
    ),
    "extra_key": (
        [good(), ScriptedJudge(extra={"confidence": 0.99})],
        "equivalence_reply_invalid",
        "reply_keys",
    ),
    "wrong_version": (
        [good(), second(lambda text: text.replace("equivalence-v1", "equivalence-v0"))],
        "equivalence_reply_invalid",
        "contract_version",
    ),
    "dropped_pair": ([good(), ScriptedJudge(drop=0)], "equivalence_reply_invalid", "pairs_shape"),
    "uppercase_yes": (
        [good(), second(lambda text: text.replace('"yes"', '"YES"'))],
        "equivalence_reply_invalid",
        "pair_verdict",
    ),
    "bool_instead_of_yes": (
        [good(), second(lambda text: text.replace('"yes"', "true"))],
        "equivalence_reply_invalid",
        "pair_verdict",
    ),
    "blank_reason": (
        [good(), ScriptedJudge(reason="  ")],
        "equivalence_reply_invalid",
        "pair_reason",
    ),
    "pair_key": (
        [good(), second(lambda text: text.replace('"reason"', '"why"', 1))],
        "equivalence_reply_invalid",
        "pair_keys",
    ),
    "unknown_id": (
        [good(), second(lambda text: text.replace('"c2"', '"c9"'))],
        "equivalence_pairing_invalid",
        "pair_ids",
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_a_refused_equivalence_reply_records_its_closed_code_and_excerpt(
    tmp_path: Path, name: str
) -> None:
    steps, reason, code = CASES[name]
    baseline = Run(tmp_path, check="structured_only").run().review_bundle
    run = Run(tmp_path, steps=steps, reply_excerpt_bytes=512)
    outcome = run.run()

    assert refusal(outcome)[0] == reason
    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.reply_failure is not None
    failure = evidence.reply_failure
    assert isinstance(failure, EquivalenceReplyFailure)
    assert failure.code == code and code in EQUIVALENCE_FAILURE_CODES
    assert failure.cap_bytes == 512 and failure.schema_version == 1
    assert failure.excerpt_bytes <= 512
    # The review bundle (hence the compiled instruction) is the one without any rewrite.
    assert baseline is not None and outcome.review_bundle is not None
    assert outcome.review_bundle.model_dump_json() == baseline.model_dump_json()
    # The record round-trips under its schema, in the outcome's own JSON.
    dumped = json.loads(outcome.model_dump_json())["merged_edit_rewrite"]["reply_failure"]
    assert EquivalenceReplyFailure.model_validate(dumped) == failure
    assert run.transport.open_calls == 0


def test_the_excerpt_holds_the_redacted_reply_up_to_the_profile_cap(tmp_path: Path) -> None:
    reply = "no json here, " + "z" * 600
    outcome = Run(tmp_path, steps=[good(), reply], reply_excerpt_bytes=16_384).run()
    failure = outcome.merged_edit_rewrite.reply_failure  # type: ignore[union-attr]
    assert failure is not None and failure.excerpt == reply and failure.cut is False
    short = Run(tmp_path, steps=[good(), reply], reply_excerpt_bytes=20).run()
    cut = short.merged_edit_rewrite.reply_failure  # type: ignore[union-attr]
    assert cut is not None and cut.excerpt == reply[:20] and cut.cut is True
    none = Run(tmp_path, steps=[good(), reply], reply_excerpt_bytes=0).run()
    bare = none.merged_edit_rewrite.reply_failure  # type: ignore[union-attr]
    assert bare is not None and bare.code == "not_json" and bare.excerpt is None


def test_the_sent_prompt_texts_are_redacted_from_the_excerpt(tmp_path: Path) -> None:
    seen: list[str] = []

    def echo(call: Any) -> str:
        seen.extend([call.system_text, call.user_text])
        return f"here: {call.system_text} / {call.user_text} / done"

    outcome = Run(tmp_path, steps=[good(), echo], reply_excerpt_bytes=65_536).run()
    failure = outcome.merged_edit_rewrite.reply_failure  # type: ignore[union-attr]
    assert failure is not None
    assert failure.excerpt == f"here: {REDACTED} / {REDACTED} / done"
    assert all(item not in json.dumps(failure.model_dump()) for item in seen)


def test_a_record_that_cannot_be_built_never_changes_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("cannot build")

    monkeypatch.setattr("image_correction.merged_vlm_edit.role_reply_failure", broken)
    outcome = Run(tmp_path, steps=[good(), "yes"], reply_excerpt_bytes=512).run()
    assert refusal(outcome) == ("equivalence_reply_invalid", 2)
    assert outcome.merged_edit_rewrite is not None
    assert outcome.merged_edit_rewrite.reply_failure is None


def test_other_outcomes_carry_no_reply_failure_and_keep_their_bytes(tmp_path: Path) -> None:
    for steps in (
        None,
        [good(), ScriptedJudge(forward={1: "no"})],
        [good(), ScriptedJudge(pairing={1: 2, 2: 1})],
        ["Sure! {}"],
    ):
        outcome = Run(tmp_path, steps=steps, reply_excerpt_bytes=512).run()
        evidence = outcome.merged_edit_rewrite
        assert evidence is not None and evidence.reply_failure is None
        assert "reply_failure" not in json.loads(outcome.model_dump_json())["merged_edit_rewrite"]


def test_an_old_evidence_record_without_the_field_still_parses_and_dumps_unchanged() -> None:
    old = {
        "status": "not_admitted",
        "reason": "equivalence_reply_invalid",
        "prompt_sha256": "a" * 64,
        "check_calls": 2,
    }
    parsed = MergedEditRewriteEvidence.model_validate(old)
    assert parsed.reply_failure is None and parsed.model_dump(mode="json") == old


# The parser's own code ------------------------------------------------------------------------


def _request() -> Any:
    original = ledger_for(PHO.original, PHO.plan)
    candidate = ledger_for(PHO.rewrite, PHO.items)
    return build_equivalence_request(
        PHO.original, PHO.rewrite, original, candidate, max_reason_characters=160
    )


@given(st.text(max_size=80))
def test_property_a_refused_reply_always_names_a_recordable_code(content: str) -> None:
    request = _request()
    try:
        parse_equivalence_reply(content, request, max_response_bytes=4096)
    except EquivalenceReplyError as error:
        assert error.failure_code in EQUIVALENCE_FAILURE_CODES
        assert error.code != "pair_ids" or error.failure_code == "pair_ids"
    else:
        raise AssertionError("free text must not be a valid equivalence reply")


def test_the_rendered_request_is_untouched() -> None:
    rendered = render_equivalence_request(_request())
    assert rendered.prompt_revision == "merged_vlm_equivalence_v02"
