"""Editor-placed ADD verification: exterior parser, judge, technical flag and gate.

Decisions 289a, 291a; pre-mortem items 1.2-1.5, 4.3, 6.2, 6.3. Every judge here is a
labelled test double; none of these tests is live VLM evidence.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.editor_contracts import (
    EditRequest,
    ImageRole,
    MaskTransport,
    RegionBinding,
    RegionSupportKind,
)
from image_correction.editor_placed_exterior import (
    EDITOR_PLACED_EXTERIOR_TEMPLATE_SHA256,
    EditorPlacedExteriorRecord,
    EditorPlacedVerification,
    ExteriorVerdict,
    exterior_request_sha256,
    is_editor_placed_request,
    judge_exterior,
    parse_exterior_reply,
)
from image_correction.result_gate import (
    EDITOR_PLACED_EXTERIOR_MISSING_REASON,
    EDITOR_PLACED_UNVERIFIED_REASON,
    EditorPlacedGateInput,
    FinalResultDecision,
    FinalResultStatus,
    apply_result_gate,
)
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationRequest,
    is_editor_placed_shape,
    verify_raw_candidate,
)
from tests.unit import test_editor_contracts as contracts
from tests.unit import test_result_gate as gates

DIGEST = "d" * 64
RETRY_REASONS = ("mandatory_visual_failure", "mandatory_requirement_failed")


def editor_placed_technical() -> Any:
    source = gates.image_bytes(changed=False)
    candidate = gates.image_bytes(changed=True)
    return verify_raw_candidate(
        TechnicalVerificationRequest(
            source_bytes=source,
            candidate_bytes=candidate,
            expected_source_sha256=hashlib.sha256(source).hexdigest(),
            claimed_candidate_sha256=hashlib.sha256(candidate).hexdigest(),
            claimed_candidate_media_type="image/png",
            expected_width=3,
            expected_height=2,
            max_candidate_bytes=100_000,
            max_image_pixels=100,
            outside_support_mode="gate",
            editor_placed=True,
            pixel_change_threshold=0,
        )
    )


TECHNICAL = editor_placed_technical()


def exterior(
    verdict: ExteriorVerdict = ExteriorVerdict.NO_CHANGE, **updates: object
) -> EditorPlacedExteriorRecord:
    values: dict[str, object] = {
        "verdict": verdict,
        "reason_code": f"editor_placed_exterior_{verdict.value}",
        "template_sha256": EDITOR_PLACED_EXTERIOR_TEMPLATE_SHA256,
        "request_sha256": DIGEST,
        "source_sha256": TECHNICAL.source_sha256,
        "candidate_sha256": TECHNICAL.candidate_sha256,
        "reply_sha256": "e" * 64,
    }
    values.update(updates)
    return EditorPlacedExteriorRecord.model_validate(values)


def decide(
    policy: str,
    reading: EditorPlacedExteriorRecord | None = None,
    **visual: Any,
) -> FinalResultDecision:
    return apply_result_gate(
        gates.gate(
            gates.visual_report(**visual),
            technical_report=TECHNICAL,
            editor_placed=EditorPlacedGateInput(
                policy=policy,  # type: ignore[arg-type]
                exterior=reading,
            ),
        )
    )


def test_technical_report_marks_only_the_exterior_unverifiable() -> None:
    assert TECHNICAL.editor_placed
    assert TECHNICAL.outcome is TechnicalOutcome.NEEDS_REVIEW
    outside = {item.check_id: item.status for item in TECHNICAL.checks}
    assert outside[TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES] is TechnicalCheckStatus.UNVERIFIABLE
    assert is_editor_placed_shape(TECHNICAL)
    # A box/global report is never the editor-placed shape, even with the same gap.
    assert not is_editor_placed_shape(gates.technical_report())  # type: ignore[arg-type]
    unflagged = TECHNICAL.model_copy(update={"editor_placed": False})
    assert not is_editor_placed_shape(unflagged)


def test_editor_placed_request_refuses_a_mask_or_global_scope() -> None:
    values = {
        "preservation_metric": None,
        "source_bytes": b"x",
        "candidate_bytes": b"y",
        "expected_source_sha256": DIGEST,
        "claimed_candidate_sha256": DIGEST,
        "claimed_candidate_media_type": "image/png",
        "expected_width": 3,
        "expected_height": 2,
        "max_candidate_bytes": 100,
        "max_image_pixels": 100,
        "outside_support_mode": "gate",
        "pixel_change_threshold": 0,
        "editor_placed": True,
    }
    with pytest.raises(ValidationError, match="neither a support mask"):
        TechnicalVerificationRequest.model_validate({**values, "global_edit": True})
    with pytest.raises(ValidationError, match="neither a support mask"):
        TechnicalVerificationRequest.model_validate({**values, "support_mask_png": b"png"})


def test_editor_placed_report_cannot_claim_a_verified_exterior() -> None:
    values = TECHNICAL.model_dump()
    values["checks"] = [
        {**item, "status": "passed"}
        if item["check_id"] == TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
        else item
        for item in values["checks"]
    ]
    with pytest.raises(ValidationError, match="keeps outside-support changes unverifiable"):
        type(TECHNICAL).model_validate(values)


def test_gate_input_binds_the_flag_and_the_policy_together() -> None:
    with pytest.raises(ValidationError, match="go together"):
        gates.gate(gates.visual_report(), technical_report=TECHNICAL)
    with pytest.raises(ValidationError, match="go together"):
        gates.gate(gates.visual_report(), editor_placed=EditorPlacedGateInput(policy="unverified"))
    with pytest.raises(ValidationError, match="never consults"):
        EditorPlacedGateInput(policy="unverified", exterior=exterior())


def test_unverified_policy_never_passes_and_needs_no_reading() -> None:
    decision = decide("unverified")
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == (EDITOR_PLACED_UNVERIFIED_REASON,)
    assert decision.editor_placed_policy == "unverified"
    with pytest.raises(ValidationError, match="never passes"):
        FinalResultDecision.model_validate(
            {
                **decision.model_dump(),
                "status": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
                "candidate_retained_sha256": TECHNICAL.candidate_sha256,
                "trusted_visual_evidence": True,
            }
        )


def test_visual_policy_passes_only_on_a_bound_no_change() -> None:
    missing = decide("visual")
    assert missing.status is FinalResultStatus.NEEDS_REVIEW
    assert missing.reason_codes == (
        EDITOR_PLACED_EXTERIOR_MISSING_REASON,
        EDITOR_PLACED_UNVERIFIED_REASON,
    )
    passed = decide("visual", exterior())
    assert passed.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert passed.editor_placed_policy == "visual"
    changed = decide("visual", exterior(ExteriorVerdict.CHANGED))
    assert changed.status is FinalResultStatus.NOT_COMPLETED
    # Not retry-shaped: rounds (282c) never re-edit an exterior change.
    assert changed.reason_codes == ("editor_placed_exterior_changed",)
    unknown = decide("visual", exterior(ExteriorVerdict.UNVERIFIABLE, reply_sha256=None))
    assert unknown.status is FinalResultStatus.NEEDS_REVIEW
    assert unknown.reason_codes == (
        "editor_placed_exterior_unverifiable",
        EDITOR_PLACED_UNVERIFIED_REASON,
    )


@pytest.mark.parametrize(
    "update",
    [
        {"source_sha256": "0" * 64},
        {"candidate_sha256": "0" * 64},
        {"template_sha256": "0" * 64},
    ],
)
def test_misbound_reading_never_passes(update: dict[str, str]) -> None:
    decision = decide("visual", exterior(**update))  # type: ignore[arg-type]
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == (
        "editor_placed_exterior_misbound",
        EDITOR_PLACED_UNVERIFIED_REASON,
    )


@pytest.mark.parametrize("policy", ["unverified", "visual"])
def test_violated_requirement_keeps_exactly_the_retry_reasons(policy: str) -> None:
    reading = exterior() if policy == "visual" else None
    decision = decide(policy, reading, mandatory_status="violated")
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    assert decision.reason_codes == RETRY_REASONS
    assert decision.editor_placed_policy == policy


def test_unresolved_review_names_the_unverifiable_exterior() -> None:
    decision = decide("visual", exterior(), mandatory_status="unverifiable")
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == (
        "mandatory_requirement_unverifiable",
        EDITOR_PLACED_UNVERIFIED_REASON,
    )


def test_reading_without_a_reply_digest_is_refused() -> None:
    with pytest.raises(ValidationError, match="received reply digest"):
        exterior(reply_sha256=None)


_STATUS = st.sampled_from(["satisfied", "violated", "unverifiable"])


@given(
    policy=st.sampled_from(["unverified", "visual"]),
    mandatory=_STATUS,
    optional=_STATUS,
    preservation=st.sampled_from(["passed", "failed", "unverifiable"]),
    uncertain=st.booleans(),
    severity=st.sampled_from([None, "blocking", "uncertain", "nonblocking"]),
    same_model=st.booleans(),
    verdict=st.sampled_from([None, *ExteriorVerdict]),
    misbind=st.sampled_from([None, "source_sha256", "candidate_sha256", "template_sha256"]),
)
def test_pass_invariant(
    policy: str,
    mandatory: str,
    optional: str,
    preservation: str,
    uncertain: bool,
    severity: str | None,
    same_model: bool,
    verdict: ExteriorVerdict | None,
    misbind: str | None,
) -> None:
    """PASSED iff visual, every check clean, and a bound ``no_change`` reading."""

    reading = None
    if policy == "visual" and verdict is not None:
        update = {} if misbind is None else {misbind: "0" * 64}
        reply = None if verdict is ExteriorVerdict.UNVERIFIABLE else "e" * 64
        reading = exterior(verdict, reply_sha256=reply, **update)
    decision = decide(
        policy,
        reading,
        mandatory_status=mandatory,
        optional_status=optional,
        preservation_status=preservation,
        uncertainties=("unsure",) if uncertain else (),
        severity=severity,
        same_model=same_model,
    )
    expected = (
        policy == "visual"
        and mandatory == optional == "satisfied"
        and preservation == "passed"
        and not uncertain
        and severity in {None, "nonblocking"}
        and verdict is ExteriorVerdict.NO_CHANGE
        and misbind is None
    )
    assert (decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS) is expected
    assert decision.editor_placed_policy == policy
    if decision.status is FinalResultStatus.NEEDS_REVIEW:
        assert EDITOR_PLACED_UNVERIFIED_REASON in decision.reason_codes


def test_parser_reads_exactly_the_allowlisted_reply() -> None:
    for item in ExteriorVerdict:
        reply = json.dumps({"request_sha256": DIGEST, "verdict": item.value})
        assert parse_exterior_reply(reply, request_sha256=DIGEST) is item
    refused = [
        None,
        b'{"request_sha256": "' + DIGEST.encode() + b'", "verdict": "no_change"}',
        "no_change",
        f'```json\n{{"request_sha256": "{DIGEST}", "verdict": "no_change"}}\n```',
        f'{{"request_sha256": "{DIGEST}", "verdict": "No_Change"}}',
        f'{{"request_sha256": "{DIGEST}", "verdict": " no_change"}}',
        f'{{"request_sha256": "{DIGEST}", "verdict": "no_change", "verdict": "no_change"}}',
        f'{{"request_sha256": "{DIGEST}", "verdict": "no_change", "note": 1}}',
        f'{{"request_sha256": "{"c" * 64}", "verdict": "no_change"}}',
        f'{{"request_sha256": "{DIGEST}", "verdict": ["no_change"]}}',
        '{"request_sha256": NaN, "verdict": "no_change"}',
        f'[{{"request_sha256": "{DIGEST}", "verdict": "no_change"}}]',
        f'{{"request_sha256": "{DIGEST}", "verdict": "no_change"}}' + " " * 4_096,
        "[" * 5_000,
    ]
    for content in refused:
        assert parse_exterior_reply(content, request_sha256=DIGEST) is None, content


@given(st.text(max_size=300))
def test_parser_never_reads_arbitrary_text_as_no_change(content: str) -> None:
    verdict = parse_exterior_reply(content, request_sha256=DIGEST)
    if verdict is not None:
        assert json.loads(content) == {"request_sha256": DIGEST, "verdict": verdict.value}


@given(
    verdict=st.one_of(st.text(max_size=20), st.integers(), st.none(), st.booleans()),
    echo=st.sampled_from([DIGEST, "c" * 64, DIGEST.upper()]),
    extra=st.dictionaries(st.text(max_size=5), st.integers(), max_size=2),
)
def test_parser_allowlist_property(verdict: object, echo: str, extra: dict[str, int]) -> None:
    payload = {**extra, "request_sha256": echo, "verdict": verdict}
    result = parse_exterior_reply(json.dumps(payload), request_sha256=DIGEST)
    clean = set(payload) == {"request_sha256", "verdict"} and echo == DIGEST
    allowed = {item.value for item in ExteriorVerdict}
    expected = ExteriorVerdict(verdict) if clean and verdict in allowed else None
    if type(verdict) is not str:
        expected = None
    assert result is expected


def png(colour: tuple[int, int, int]) -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", (8, 6), colour).save(output, format="PNG")
        return output.getvalue()


def editor_placed_request(
    *, descriptions: Sequence[str] = ("A red kite in the sky.",)
) -> EditRequest:
    payload = contracts.request_payload(mask_transport=MaskTransport.NONE)
    source = contracts.image_payload("source-image", ImageRole.SOURCE, png((0, 0, 0)))
    payload["source"] = source
    payload["references"] = ()
    edit = payload["edits"][0]  # type: ignore[index]
    payload["edits"] = (edit.model_copy(update={"reference_ids": ()}),)
    region = payload["regions"][0]  # type: ignore[index]
    payload["regions"] = (
        region.model_copy(
            update={
                "support_kind": RegionSupportKind.EDITOR_PLACED,
                "description": descriptions[0],
                "source_sha256": source.descriptor.sha256,
            }
        ),
    )
    return EditRequest.model_validate(payload)


class ScriptedJudge:
    """Labelled test double for the route's inline VLM client."""

    def __init__(self, reply: object = None, *, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        deadline_monotonic: float | None = None,
    ) -> tuple[str, str]:
        self.calls.append(
            {
                "system_text": system_text,
                "user_text": user_text,
                "images": images,
                "response_schema": response_schema,
                "deadline": deadline_monotonic,
            }
        )
        if self.error is not None:
            raise self.error
        reply = self.reply
        if callable(reply):
            reply = reply(json.loads(user_text)["request_sha256"])
        return reply, "f" * 64  # type: ignore[return-value]


def _answer(verdict: str) -> Any:
    return lambda digest: json.dumps({"request_sha256": digest, "verdict": verdict})


def judge(judge_double: ScriptedJudge | None, **kwargs: Any) -> EditorPlacedExteriorRecord:
    request = editor_placed_request()
    candidate = contracts.image_payload("candidate-1", ImageRole.CANDIDATE, png((9, 9, 9)))
    verification = EditorPlacedVerification(
        policy="visual", timeout_seconds=5.0, judge=judge_double
    )
    kwargs.setdefault("deadline_monotonic", None)
    kwargs.setdefault("monotonic", lambda: 100.0)
    return judge_exterior(verification, request, candidate, **kwargs)


def test_judge_reads_one_bound_reply_and_passes_additions_as_data() -> None:
    double = ScriptedJudge(_answer("no_change"))
    record = judge(double, deadline_monotonic=103.0)
    assert record.verdict is ExteriorVerdict.NO_CHANGE
    assert len(double.calls) == 1
    call = double.calls[0]
    # The tighter of the job deadline and the configured timeout bounds the call.
    assert call["deadline"] == 103.0
    assert [item.label for item in call["images"]] == ["SOURCE", "CANDIDATE"]
    assert json.loads(call["user_text"])["requested_additions"] == ["A red kite in the sky."]
    assert "A red kite" not in call["system_text"]
    request = editor_placed_request()
    assert record.request_sha256 == exterior_request_sha256(
        source_sha256=request.source.descriptor.sha256,
        candidate_sha256=record.candidate_sha256,
        additions=("A red kite in the sky.",),
    )
    assert record.source_sha256 == request.source.descriptor.sha256
    assert record.template_sha256 == EDITOR_PLACED_EXTERIOR_TEMPLATE_SHA256


@pytest.mark.parametrize(
    ("double", "deadline", "reason", "calls"),
    [
        (None, None, "editor_placed_exterior_judge_unavailable", 0),
        (ScriptedJudge(_answer("no_change")), 100.0, "editor_placed_exterior_deadline_expired", 0),
        (ScriptedJudge(error=TimeoutError()), None, "editor_placed_exterior_judge_failed", 1),
        (ScriptedJudge("no_change"), None, "editor_placed_exterior_reply_invalid", 1),
        (
            ScriptedJudge(json.dumps({"request_sha256": "c" * 64, "verdict": "no_change"})),
            None,
            "editor_placed_exterior_reply_invalid",
            1,
        ),
    ],
)
def test_judge_fails_closed_without_retry(
    double: ScriptedJudge | None, deadline: float | None, reason: str, calls: int
) -> None:
    record = judge(double, deadline_monotonic=deadline)
    assert record.verdict is ExteriorVerdict.UNVERIFIABLE
    assert record.reason_code == reason
    assert (0 if double is None else len(double.calls)) == calls


def test_reply_for_another_candidate_cannot_be_replayed() -> None:
    first = judge(ScriptedJudge(_answer("no_change")))
    replay = json.dumps({"request_sha256": first.request_sha256, "verdict": "no_change"})
    request = editor_placed_request()
    other = contracts.image_payload("candidate-2", ImageRole.CANDIDATE, png((7, 7, 7)))
    record = judge_exterior(
        EditorPlacedVerification(policy="visual", timeout_seconds=5.0, judge=ScriptedJudge(replay)),
        request,
        other,
        deadline_monotonic=None,
    )
    assert record.verdict is ExteriorVerdict.UNVERIFIABLE


def test_verification_settings_are_validated() -> None:
    with pytest.raises(ValueError, match="timeout"):
        EditorPlacedVerification(policy="visual", timeout_seconds=0.0)
    with pytest.raises(ValueError, match="timeout"):
        EditorPlacedVerification(policy="visual", timeout_seconds=float("inf"))
    with pytest.raises(ValueError, match="policy"):
        EditorPlacedVerification(policy="always", timeout_seconds=1.0)  # type: ignore[arg-type]
    assert is_editor_placed_request(editor_placed_request())
    assert not is_editor_placed_request(contracts.request(mask_transport=MaskTransport.NONE))


def test_region_binding_carries_the_editor_placed_kind() -> None:
    binding = editor_placed_request().regions[0]
    assert type(binding) is RegionBinding
    assert binding.support_kind is RegionSupportKind.EDITOR_PLACED
