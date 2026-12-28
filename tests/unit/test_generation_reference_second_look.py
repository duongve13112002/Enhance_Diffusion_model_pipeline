"""Decision 945: the second look at reference-bound requirement rows (R-261, R-234, R-260).

The verifier transport, the reference verifier call and the identity judge are labelled doubles
(``ScriptedLook`` below, ``generation_acceptance_doubles``); nothing here is live inference. The
invariant under test: a row bound to a reference stays satisfied only on a strictly valid ``met``
reading, and a second-look ``not_met`` or a missing reading never yields a pass.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import generation_reference_second_look as look
from image_correction.audit_plan import RequirementStatus
from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationReferenceSecondLookSettings,
    GenerationReferenceVerificationSettings,
)
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import (
    SECOND_LOOK_NOT_ASKED,
    SECOND_LOOK_UNAVAILABLE_REASON,
    CandidateVerdict,
    GenerationAcceptanceError,
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationReferenceItem,
    accept_generation_candidates,
    judge_candidate,
    second_look_row_ids,
    second_look_rows,
)
from image_correction.generation_reference_second_look import (
    SecondLookBudget,
    SecondLookReading,
    SecondLookReference,
    SecondLookRow,
    SecondLookStage,
    apply_readings,
    ask_rows,
    parse_readings,
    response_schema,
    second_look_status,
)
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.generation_requirement_verdicts import requirement_verdict_record
from image_correction.result_gate import FinalResultStatus
from image_correction.verification_contracts import RequirementCheck
from tests.config_factories import generation_acceptance_payload
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    MISSING,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    identity_evidence,
    image_payload,
    make_report,
    observation_reply,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.test_generation_retrieval import REFERENCE_VERIFICATION, SECOND_LOOK_OFF

PROMPT, LEDGER = tags_ledger()
IDS = tuple(item.id for item in LEDGER.requirements)
SETTINGS = GenerationReferenceSecondLookSettings.model_validate({**SECOND_LOOK_OFF, "mode": "on"})
MODEL = "second-look-model"


def _settings(**updates: Any) -> GenerationReferenceSecondLookSettings:
    return GenerationReferenceSecondLookSettings.model_validate(
        {**SECOND_LOOK_OFF, "mode": "on", **updates}
    )


class ScriptedLook:
    """A labelled ``ReferenceVerifyCallable`` double: verdict per wire row, or a raw reply."""

    def __init__(
        self,
        verdicts: Mapping[str, str] | str = "met",
        *,
        content: str | None = None,
        error: Exception | None = None,
        model: str = MODEL,
        sha256: str | None = None,
    ) -> None:
        self.verdicts = verdicts
        self.content = content
        self.error = error
        self.model = model
        self.sha256 = sha256
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        self.calls.append(
            {
                "system_text": system_text,
                "user_text": user_text,
                "images": tuple(images),
                "owner_run_id": owner_run_id,
                "schema": response_schema,
                "timeout_seconds": timeout_seconds,
            }
        )
        if self.error is not None:
            raise self.error
        if self.content is not None:
            content = self.content
        else:
            ids = response_schema["properties"]["rows"]["items"]["properties"]["row_id"]["enum"]
            content = json.dumps(
                {
                    "rows": [
                        {
                            "row_id": wire,
                            "verdict": (
                                self.verdicts
                                if isinstance(self.verdicts, str)
                                else self.verdicts.get(wire, "met")
                            ),
                            "reason": f"the candidate row {wire}",
                        }
                        for wire in ids
                    ]
                }
            )
        digest = self.sha256 or hashlib.sha256(content.encode("utf-8")).hexdigest()
        return VerifierReply(content, digest, self.model, call_id=f"call-{len(self.calls)}")


def _stage(verifier: ScriptedLook, **settings: Any) -> SecondLookStage:
    return SecondLookStage(_settings(**settings), verifier, provider_id="local")


def _row(identifier: str = "r0", *, colors: Sequence[str] = ("#112233",)) -> SecondLookRow:
    refs = tuple(
        SecondLookReference(
            f"k{index}", f"subject {index}", reference_item(f"k{index}", color, [identifier]).image
        )
        for index, color in enumerate(colors)
    )
    return SecondLookRow(identifier, f"requirement {identifier}", refs)


def _ask(
    stage: SecondLookStage,
    rows: Sequence[SecondLookRow],
    *,
    budget: SecondLookBudget | None = None,
    remaining: float = 600.0,
    cancelled: bool | Callable[[], bool] = False,
    allow_cloud: bool = True,
    original_prompt_sha256: str = "0" * 64,
) -> tuple[SecondLookReading, ...]:
    from tests.support.generation_media import fixture_media_authority

    return ask_rows(
        stage,
        budget or SecondLookBudget.start(stage.settings),
        candidate=generation_candidate(0, "red").image,
        rows=rows,
        request_text=PROMPT,
        job_id=JOB_ID,
        allow_cloud=allow_cloud,
        original_prompt_sha256=original_prompt_sha256,
        remaining_seconds=lambda: remaining,
        cancelled=cancelled if callable(cancelled) else lambda: cancelled,
        media_authority=fixture_media_authority(
            JOB_ID,
            original_prompt_sha256,
            (
                reference.image.descriptor.sha256
                for row in rows
                for reference in row.references
                if not isinstance(reference.image, AutomaticReferenceImage)
            ),
        ),
    )


# --- the template and the reply parser -----------------------------------------------------


def test_the_config_template_id_is_the_module_template_id() -> None:
    allowed = get_args(GenerationReferenceSecondLookSettings.model_fields["template_id"].annotation)
    assert allowed == (look.TEMPLATE_ID,)
    assert (
        hashlib.sha256(f"{look.TEMPLATE_ID}\0{look.SYSTEM_TEXT}".encode()).hexdigest()
        == look.TEMPLATE_SHA256
    )


def test_the_prompt_document_mirrors_the_code_owned_template() -> None:
    document = (
        Path(__file__).resolve().parents[2] / "prompts/vlm/generation-reference-second-look.md"
    ).read_text(encoding="utf-8")
    assert f"```text\n{look.SYSTEM_TEXT}\n```" in document
    assert look.TEMPLATE_SHA256 in document
    assert look.TEMPLATE_ID in document


def _reply(rows: Any) -> str:
    return json.dumps({"rows": rows})


def _entry(row_id: str = "Q1", verdict: str = "met", reason: str = "shows it") -> dict[str, str]:
    return {"row_id": row_id, "verdict": verdict, "reason": reason}


def test_a_strict_reply_names_every_row_once() -> None:
    parsed = parse_readings(_reply([_entry("Q2", "not_met"), _entry("Q1")]), ["Q1", "Q2"], 400)
    assert parsed == {"Q1": ("met", "shows it"), "Q2": ("not_met", "shows it")}


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        json.dumps({"rows": [], "extra": 1}),
        _reply([]),
        _reply([_entry("Q1"), _entry("Q1")]),
        _reply([_entry("Q1"), _entry("Q9")]),
        _reply([_entry("Q1", "yes"), _entry("Q2")]),
        _reply([_entry("Q1", "MET"), _entry("Q2")]),
        _reply([_entry("Q1", reason=""), _entry("Q2")]),
        _reply([_entry("Q1", reason="   "), _entry("Q2")]),
        _reply([_entry("Q1", reason="x" * 401), _entry("Q2")]),
        _reply([{**_entry("Q1"), "extra": 1}, _entry("Q2")]),
        _reply([_entry("Q1")]),
        _reply([_entry("Q1"), _entry("Q2"), _entry("Q3")]),
        _reply([_entry(1, "met"), _entry("Q2")]),  # type: ignore[arg-type]
        '{"rows": [{"row_id": "Q1", "verdict": "met", "reason": "a"}, ' + '{"row_id": "Q1"',
    ],
)
def test_every_other_reply_is_refused(content: str) -> None:
    assert parse_readings(content, ["Q1", "Q2"], 400) is None


@given(st.text(max_size=300))
def test_no_text_ever_makes_the_parser_raise_or_invent_a_row(content: str) -> None:
    parsed = parse_readings(content, ["Q1", "Q2"], 400)
    assert parsed is None or set(parsed) == {"Q1", "Q2"}


def test_the_schema_asks_for_exactly_the_listed_rows() -> None:
    schema = response_schema(["Q1", "Q2"], 123)
    rows = schema["properties"]["rows"]
    assert (rows["minItems"], rows["maxItems"]) == (2, 2)
    item = rows["items"]["properties"]
    assert item["row_id"]["enum"] == ["Q1", "Q2"]
    assert item["verdict"]["enum"] == ["met", "not_met", "unknown"]
    assert item["reason"]["maxLength"] == 123


# --- ask_rows: the call, its failure paths and the budget ----------------------------------


def test_a_met_reading_binds_the_call_the_reply_and_the_model() -> None:
    verifier = ScriptedLook()
    (reading,) = _ask(_stage(verifier), [_row()])
    assert (reading.outcome, reading.failure, reading.call) == ("met", None, 1)
    assert reading.model == MODEL
    assert reading.call_id == "call-1"
    assert reading.response_sha256 is not None and len(reading.response_sha256) == 64
    (call,) = verifier.calls
    # Image 1 is the candidate, then the row's reference; the system text is the code-owned one.
    assert [image.label for image in call["images"]] == ["CANDIDATE", "REF1"]
    assert call["system_text"] == look.SYSTEM_TEXT
    assert call["owner_run_id"] == JOB_ID
    body = json.loads(call["user_text"])
    assert body["rows"][0]["row_id"] == "Q1"
    assert body["rows"][0]["reference_positions"] == [2]
    assert body["images"][1] == {"position": 2, "role": "reference", "subject": "subject 0"}
    assert 0 < call["timeout_seconds"] <= SETTINGS.timeout_seconds


@pytest.mark.parametrize(
    ("verdict", "status"),
    [
        ("met", RequirementStatus.SATISFIED),
        ("not_met", RequirementStatus.VIOLATED),
        ("unknown", RequirementStatus.UNVERIFIABLE),
    ],
)
def test_each_answer_maps_to_one_status(verdict: str, status: RequirementStatus) -> None:
    (reading,) = _ask(_stage(ScriptedLook(verdict)), [_row()])
    assert reading.outcome == verdict
    assert second_look_status(reading) is status


def test_two_rows_share_one_call_only_when_the_profile_says_so() -> None:
    rows = [_row("r0"), _row("r1", colors=("#223344",))]
    single = ScriptedLook()
    assert [item.call for item in _ask(_stage(single), rows)] == [1, 2]
    shared = ScriptedLook({"Q2": "not_met"})
    readings = _ask(_stage(shared, max_rows_per_call=2), rows)
    assert len(shared.calls) == 1
    assert [(item.requirement_id, item.outcome, item.call) for item in readings] == [
        ("r0", "met", 1),
        ("r1", "not_met", 1),
    ]


def test_a_reference_shared_by_two_rows_is_sent_once() -> None:
    first = _row("r0")
    shared = SecondLookRow("r1", "requirement r1", first.references)
    verifier = ScriptedLook()
    _ask(_stage(verifier, max_rows_per_call=2), [first, shared])
    assert len(verifier.calls[0]["images"]) == 2


@pytest.mark.parametrize(
    ("verifier", "code"),
    [
        (ScriptedLook(content="not json"), "reply_invalid"),
        (ScriptedLook(content=_reply([_entry("Q1"), _entry("Q2")])), "reply_invalid"),
        (ScriptedLook(sha256="0" * 64), "reply_unbound"),
        (ScriptedLook(model=""), "reply_unbound"),
        (ScriptedLook(error=RuntimeError("down")), "call_failed"),
        (ScriptedLook(error=ReferenceVerifierError("timeout", "slow")), "vlm_timeout"),
    ],
)
def test_a_bad_reply_or_a_failed_call_is_unavailable_never_met(
    verifier: ScriptedLook, code: str
) -> None:
    (reading,) = _ask(_stage(verifier), [_row()])
    assert (reading.outcome, reading.failure) == ("unavailable", code)
    assert second_look_status(reading) is RequirementStatus.UNVERIFIABLE


def test_another_reporting_model_inside_one_job_is_refused() -> None:
    budget = SecondLookBudget.start(SETTINGS)
    stage = _stage(ScriptedLook())
    assert _ask(stage, [_row()], budget=budget)[0].outcome == "met"
    other = _stage(ScriptedLook(model="another-model"))
    (reading,) = _ask(other, [_row()], budget=budget)
    assert (reading.outcome, reading.failure) == ("unavailable", "model_inconsistent")


def test_the_call_cap_is_per_job_and_a_refused_chunk_makes_no_call() -> None:
    verifier = ScriptedLook()
    stage = _stage(verifier, max_calls_per_job=1)
    budget = SecondLookBudget.start(stage.settings)
    readings = _ask(stage, [_row("r0"), _row("r1")], budget=budget)
    assert [(item.outcome, item.failure) for item in readings] == [
        ("met", None),
        ("unavailable", "call_cap_reached"),
    ]
    assert len(verifier.calls) == 1
    assert _ask(stage, [_row("r2")], budget=budget)[0].failure == "call_cap_reached"
    assert len(verifier.calls) == 1


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [({"remaining": 0.0}, "stage_deadline"), ({"cancelled": True}, "cancelled")],
)
def test_a_spent_deadline_or_a_cancellation_makes_no_call(
    kwargs: dict[str, Any], code: str
) -> None:
    verifier = ScriptedLook()
    (reading,) = _ask(_stage(verifier), [_row()], **kwargs)
    assert (reading.failure, reading.call) == (code, None)
    assert verifier.calls == []


def test_a_refused_admission_makes_no_call() -> None:
    verifier = ScriptedLook()
    seen: list[dict[str, Any]] = []

    def refuse(**kwargs: Any) -> str:
        seen.append(kwargs)
        return "cloud_not_allowed"

    stage = SecondLookStage(SETTINGS, verifier, refuse)
    (reading,) = _ask(stage, [_row()], allow_cloud=False)
    assert reading.failure == "admission_cloud_not_allowed"
    assert verifier.calls == []
    assert seen == [{"allow_cloud": False, "original_prompt_sha256": "0" * 64}]
    accepted = SecondLookStage(SETTINGS, verifier, lambda **_: None, provider_id="claude")
    assert _ask(accepted, [_row()])[0].outcome == "met"


def test_an_unreadable_or_oversized_image_is_never_sent() -> None:
    verifier = ScriptedLook()
    big = _stage(verifier, max_image_bytes=10)
    assert _ask(big, [_row()])[0].failure == "candidate_image_invalid"
    pixels = _stage(verifier, max_image_pixels=1)
    assert _ask(pixels, [_row()])[0].failure == "candidate_image_invalid"
    tight = generation_candidate(0, "red").image.descriptor.byte_count
    reference_too_big = _stage(verifier, max_image_bytes=tight)
    wide = image_payload("ref-wide", ImageRole.REFERENCE, "#445566", size=(64, 64))
    row = SecondLookRow("r0", "text", (SecondLookReference("k", "subject", wide),))
    assert _ask(reference_too_big, [row])[0].failure == "reference_image_invalid"
    assert verifier.calls == []


def test_a_guarded_automatic_reference_never_leaves_the_process() -> None:
    verifier = ScriptedLook()
    guarded = object.__new__(AutomaticReferenceImage)
    row = SecondLookRow("r0", "text", (SecondLookReference("k", "subject", guarded),))
    (reading,) = _ask(_stage(verifier), [row])
    assert reading.failure == "reference_not_releasable"
    assert verifier.calls == []


def test_a_reading_without_a_failure_cannot_be_unavailable() -> None:
    with pytest.raises(ValueError, match="unavailable"):
        SecondLookReading("r0", "satisfied", "unavailable")
    with pytest.raises(ValueError, match="unavailable"):
        SecondLookReading("r0", "satisfied", "met", failure="x")
    with pytest.raises(ValueError, match="vocabulary"):
        SecondLookReading("r0", "satisfied", "yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="mode on"):
        SecondLookStage(_settings(mode="off"), ScriptedLook())


# --- apply_readings: the allowlist ---------------------------------------------------------

STATUSES = list(RequirementStatus)


def _check(identifier: str, status: RequirementStatus) -> RequirementCheck:
    return RequirementCheck(requirement_id=identifier, status=status, evidence="first look")


def _reading(identifier: str, outcome: str) -> SecondLookReading:
    # Test-only loose values: the literal-typed fields take whatever the case names.
    loose_outcome: Any = outcome
    loose_failure: Any = "call_failed" if outcome == "unavailable" else None
    return SecondLookReading(identifier, "satisfied", loose_outcome, "why", loose_failure)


@given(
    st.lists(st.sampled_from(STATUSES), min_size=1, max_size=6),
    st.lists(
        st.sampled_from(["met", "not_met", "unknown", "unavailable", None]), min_size=6, max_size=6
    ),
)
def test_the_second_look_never_raises_a_status_and_keeps_satisfied_only_on_met(
    statuses: list[RequirementStatus], outcomes: list[str | None]
) -> None:
    checks = [_check(f"r{index}", status) for index, status in enumerate(statuses)]
    readings = {
        check.requirement_id: _reading(check.requirement_id, outcome)
        for check, outcome in zip(checks, outcomes, strict=False)
        if outcome is not None and check.status is RequirementStatus.SATISFIED
    }
    applied = apply_readings(checks, readings)
    assert [item.requirement_id for item in applied] == [item.requirement_id for item in checks]
    for before, after in zip(checks, applied, strict=True):
        reading = readings.get(before.requirement_id)
        if reading is None:
            assert after == before
        elif reading.outcome == "met":
            assert after.status is RequirementStatus.SATISFIED
        else:
            assert after.status is not RequirementStatus.SATISFIED
            assert after.evidence.startswith("second look: ")
            expected = RequirementStatus.VIOLATED if reading.outcome == "not_met" else None
            assert expected is None or after.status is expected


@pytest.mark.parametrize("status", [s for s in STATUSES if s is not RequirementStatus.SATISFIED])
def test_a_reading_on_a_row_that_was_not_satisfied_is_refused(status: RequirementStatus) -> None:
    with pytest.raises(ValueError, match="satisfied row"):
        apply_readings([_check("r0", status)], {"r0": _reading("r0", "met")})


def test_a_reading_of_a_row_outside_the_report_is_refused() -> None:
    with pytest.raises(ValueError, match="outside the report"):
        apply_readings([_check("r0", RequirementStatus.SATISFIED)], {"r9": _reading("r9", "met")})


def test_the_lowered_evidence_is_the_second_look_text_cut_to_the_record_bound() -> None:
    reading = SecondLookReading("r0", "satisfied", "not_met", "z" * 10_000)
    (lowered,) = apply_readings([_check("r0", RequirementStatus.SATISFIED)], {"r0": reading})
    assert lowered.evidence.startswith("second look: zzz")
    assert len(lowered.evidence) <= 4096


# --- judge_candidate and the driver ---------------------------------------------------------


def _bound_refs() -> tuple[GenerationReferenceItem, ...]:
    return (reference_item("k1", "#112233", [IDS[0]]),)


def _judged(
    readings: Mapping[str, SecondLookReading] | None,
    *,
    statuses: dict[str, str] | None = None,
    identity: bool = True,
) -> CandidateVerdict:
    candidate = generation_candidate(0, "red")
    refs = _bound_refs()
    report = make_report(
        LEDGER, candidate, original_prompt=PROMPT, references=refs, statuses=statuses
    )
    return judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=report,
        references=refs,
        identity=identity_evidence(candidate, refs, {}) if identity else None,
        count_gate=LISTED_GATE,
        second_look=readings,
    )


def test_a_profile_without_the_second_look_is_unchanged() -> None:
    verdict = _judged(None)
    assert verdict.passed and verdict.second_look == ()
    assert SECOND_LOOK_UNAVAILABLE_REASON not in verdict.reason_codes


def test_a_met_second_look_keeps_the_pass_and_is_recorded() -> None:
    verdict = _judged({IDS[0]: _reading(IDS[0], "met")})
    assert verdict.passed
    assert [item.outcome for item in verdict.second_look] == ["met"]


def test_a_not_met_second_look_overrides_the_first_met() -> None:
    verdict = _judged({IDS[0]: _reading(IDS[0], "not_met")})
    assert not verdict.passed
    assert verdict.status is FinalResultStatus.NOT_COMPLETED
    assert verdict.violated_count == 1
    assert verdict.verification is not None
    row = next(c for c in verdict.verification.payload.checks if c.requirement_id == IDS[0])
    assert row.status is RequirementStatus.VIOLATED and row.evidence.startswith("second look:")


@pytest.mark.parametrize("outcome", ["unknown", "unavailable"])
def test_an_unreadable_second_look_leaves_the_row_unverifiable(outcome: str) -> None:
    verdict = _judged({IDS[0]: _reading(IDS[0], outcome)})
    assert not verdict.passed
    assert verdict.unverifiable_count == 1
    assert (SECOND_LOOK_UNAVAILABLE_REASON in verdict.reason_codes) is (outcome == "unavailable")


def test_a_row_nobody_asked_about_is_never_satisfied() -> None:
    verdict = _judged({})
    assert not verdict.passed
    assert verdict.unverifiable_count == 1
    (reading,) = verdict.second_look
    assert (reading.outcome, reading.failure) == ("unavailable", SECOND_LOOK_NOT_ASKED)
    assert SECOND_LOOK_UNAVAILABLE_REASON in verdict.reason_codes


def test_a_candidate_with_a_violated_row_is_not_asked_and_gets_no_made_up_reading() -> None:
    verdict = _judged({}, statuses={"r1": "no - missing"})
    assert verdict.violated_count >= 1 and verdict.second_look == ()


def test_a_reading_for_a_row_without_a_reference_is_a_binding_violation() -> None:
    with pytest.raises(GenerationAcceptanceError, match="second_look_binding_invalid"):
        _judged({IDS[2]: _reading(IDS[2], "met")})
    with pytest.raises(GenerationAcceptanceError, match="second_look_binding_invalid"):
        _judged({IDS[0]: _reading(IDS[1], "met")})


@given(
    st.lists(
        st.one_of(
            st.none(),
            st.sampled_from(["met", "not_met", "unknown", "unavailable"]),
        ),
        min_size=1,
        max_size=1,
    )
)
def test_only_a_met_reading_ever_yields_a_pass(outcomes: list[str | None]) -> None:
    (outcome,) = outcomes
    readings = {} if outcome is None else {IDS[0]: _reading(IDS[0], outcome)}
    verdict = _judged(readings)
    assert verdict.passed is (outcome == "met")
    if outcome != "met":
        assert verdict.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
        assert verdict.mandatory_satisfied < verdict.mandatory_total


def test_a_stored_reading_that_disagrees_with_the_report_is_refused() -> None:
    verdict = _judged({IDS[0]: _reading(IDS[0], "not_met")})
    forged = dataclasses.replace(verdict.second_look[0], outcome="met")
    with pytest.raises(GenerationAcceptanceError):
        dataclasses.replace(verdict, second_look=(forged,))
    with pytest.raises(GenerationAcceptanceError, match="verdict_second_look_invalid"):
        dataclasses.replace(verdict, second_look=[forged])  # type: ignore[arg-type]


def test_the_rows_asked_are_the_satisfied_reference_bound_ones_with_their_own_references() -> None:
    candidate = generation_candidate(0, "red")
    refs = (
        reference_item("k1", "#112233", [IDS[0]]),
        reference_item("k2", "#223344", [IDS[0], IDS[3]]),
    )
    report = make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs)
    assert second_look_row_ids(report, refs) == (IDS[0], IDS[3])
    rows = second_look_rows(LEDGER, report, refs)
    assert [row.requirement_id for row in rows] == [IDS[0], IDS[3]]
    assert [[ref.keyword_id for ref in row.references] for row in rows] == [["k1", "k2"], ["k2"]]
    assert all(row.text for row in rows)


def _accept(
    stage: SecondLookStage | None,
    candidates: Sequence[GenerationCandidate],
    *,
    refs: Sequence[GenerationReferenceItem] | None = None,
    transport: ScriptedTransport | None = None,
) -> GenerationAcceptanceResult:
    return asyncio.run(
        accept_generation_candidates(
            job_id=JOB_ID,
            ledger=LEDGER,
            original_prompt=PROMPT,
            candidates=candidates,
            references=_bound_refs() if refs is None else refs,
            cap_reasons=(),
            settings=_acceptance_settings(),
            verifier=real_verifier(transport or ScriptedTransport()),
            judge=ScriptedJudge(),
            dino_client=None,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
            count_gate=LISTED_GATE,
            second_look=stage,
        )
    )


def _acceptance_settings() -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload())


def test_the_driver_asks_each_passing_candidate_about_its_bound_row_once() -> None:
    verifier = ScriptedLook()
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    result = _accept(_stage(verifier), candidates)
    assert len(verifier.calls) == 2
    assert {call["owner_run_id"] for call in verifier.calls} == {JOB_ID}
    assert [len(call["images"]) for call in verifier.calls] == [2, 2]
    assert result.automatic_passes == (0, 1)
    assert all(len(item.second_look) == 1 for item in result.ranked)


def test_the_driver_second_look_not_met_removes_the_pass_of_that_candidate_only() -> None:
    verifier = ScriptedLook()
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    original = verifier.__call__

    def per_candidate(**kwargs: Any) -> VerifierReply:
        # The candidate image is the first attachment: only the red one is a wrong object.
        red = kwargs["images"][0].sha256 == candidates[0].image.descriptor.sha256
        verifier.verdicts = "not_met" if red else "met"
        return original(**kwargs)

    stage = SecondLookStage(SETTINGS, per_candidate, provider_id="local")  # type: ignore[arg-type]
    result = _accept(stage, candidates)
    assert result.automatic_passes == (1,)
    by_index = {item.candidate_index: item for item in result.ranked}
    assert by_index[0].status is FinalResultStatus.NOT_COMPLETED
    assert by_index[1].passed


def test_the_driver_never_passes_a_candidate_the_call_cap_did_not_reach() -> None:
    verifier = ScriptedLook()
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    result = _accept(_stage(verifier, max_calls_per_job=1), candidates)
    assert len(verifier.calls) == 1
    assert len(result.automatic_passes) == 1
    other = next(item for item in result.ranked if not item.passed)
    assert other.second_look[0].failure == "call_cap_reached"
    assert SECOND_LOOK_UNAVAILABLE_REASON in other.reason_codes


def test_the_driver_never_passes_when_the_provider_fails() -> None:
    verifier = ScriptedLook(error=RuntimeError("provider down"))
    result = _accept(_stage(verifier), [generation_candidate(0, "red")])
    assert result.automatic_passes == ()
    assert result.best.second_look[0].failure == "call_failed"


def test_the_driver_asks_nothing_about_a_candidate_the_first_look_already_failed() -> None:
    verifier = ScriptedLook()
    transport = ScriptedTransport(per_call=lambda call: observation_reply(call, {"r1": MISSING}))
    result = _accept(_stage(verifier), [generation_candidate(0, "red")], transport=transport)
    assert verifier.calls == []
    assert result.automatic_passes == ()


def test_the_driver_without_a_stage_makes_no_second_look() -> None:
    result = _accept(None, [generation_candidate(0, "red")])
    assert result.automatic_passes == (0,)
    assert result.best.second_look == ()


# --- the budget is per job (refrv F2) and bounded by the stage (refrv F1) ----------------------


def test_the_call_cap_holds_over_two_accept_rounds_of_one_job() -> None:
    # A count_reseed round verifies again through the same job's stage budgets: one call in total.
    verifier = ScriptedLook()
    stage = _stage(verifier, max_calls_per_job=1)
    first = _accept(stage, [generation_candidate(0, "red")])
    second = _accept(stage, [generation_candidate(1, "green")])
    assert len(verifier.calls) == 1
    assert first.automatic_passes == (0,)
    assert second.automatic_passes == ()
    assert second.best.second_look[0].failure == "call_cap_reached"
    assert SECOND_LOOK_UNAVAILABLE_REASON in second.best.reason_codes


def test_a_stage_rebuilt_per_accept_shares_the_job_budget_through_the_budgets_mapping() -> None:
    verifier = ScriptedLook()
    budgets: dict[str, SecondLookBudget] = {}
    for index, color in enumerate(("red", "green")):
        stage = SecondLookStage(
            _settings(max_calls_per_job=1), verifier, budgets=budgets, provider_id="local"
        )
        _accept(stage, [generation_candidate(index, color)])
    assert len(verifier.calls) == 1
    assert list(budgets) == [JOB_ID]
    assert budgets[JOB_ID].calls == 1


def test_each_job_has_its_own_budget_started_at_its_first_look() -> None:
    stage = _stage(ScriptedLook(), max_calls_per_job=1)
    assert stage.budgets == {}
    first = stage.budget_for("job-a")
    assert stage.budget_for("job-a") is first
    assert stage.budget_for("job-b") is not first
    first.calls = 1
    assert stage.budget_for("job-b").calls == 0


def test_a_spent_stage_timer_leaves_every_row_unverifiable_and_keeps_the_first_look() -> None:
    verifier = ScriptedLook()
    stage = _stage(verifier)
    stage.budgets[JOB_ID] = SecondLookBudget(stage_end=time.monotonic() - 1.0)
    result = _accept(stage, [generation_candidate(0, "red")])
    assert verifier.calls == []
    assert result.automatic_passes == ()
    best = result.best
    assert best.second_look[0].failure == "stage_deadline"
    assert SECOND_LOOK_UNAVAILABLE_REASON in best.reason_codes
    # The first look is not lost: the candidate keeps its report, its rows and its ranking.
    assert best.verification is not None and len(result.ranked) == 1
    assert best.violated_count == 0 and best.second_look[0].first_status == "satisfied"
    # Only the covered row was lowered (to unverifiable); the other rows keep the first look.
    assert best.unverifiable_count == 1 and best.mandatory_satisfied == best.mandatory_total - 1


def test_a_second_look_slower_than_the_remaining_stage_wall_leaves_the_rows_unverifiable() -> None:
    # Refrv F1: the first look used the stage wall up (wall end in the past) while the job deadline
    # and the second look's own timer are far away: nothing is asked and the first look is kept.
    verifier = ScriptedLook()
    stage = SecondLookStage(
        _settings(), verifier, wall_end=time.monotonic() - 1.0, provider_id="local"
    )
    result = _accept(stage, [generation_candidate(0, "red")])
    assert verifier.calls == []
    assert result.automatic_passes == ()
    best = result.best
    assert best.second_look[0].failure == "stage_deadline"
    assert SECOND_LOOK_UNAVAILABLE_REASON in best.reason_codes
    assert best.verification is not None and len(result.ranked) == 1
    assert best.violated_count == 0 and best.second_look[0].first_status == "satisfied"
    # With room left in the wall the same stage asks and passes.
    roomy = SecondLookStage(
        _settings(), ScriptedLook(), wall_end=time.monotonic() + 600.0, provider_id="local"
    )
    assert _accept(roomy, [generation_candidate(0, "red")]).automatic_passes == (0,)


def test_the_stage_wall_includes_the_second_look_only_while_it_is_on() -> None:
    from tests.unit.generation_pipeline_doubles import pipeline_settings

    base = pipeline_settings()
    verification = base.retrieval.reference_verification
    deadline = base.deadlines.verification_seconds
    assert base.verification_stage_seconds == deadline
    on = base.model_copy(
        update={
            "retrieval": base.retrieval.model_copy(
                update={
                    "reference_verification": verification.model_copy(
                        update={
                            "second_look": verification.second_look.model_copy(
                                update={"mode": "on", "timeout_seconds": 37}
                            )
                        }
                    )
                }
            )
        }
    )
    assert on.verification_stage_seconds == deadline + 37


# --- the requirement-verdict record --------------------------------------------------------


def test_the_verdict_rows_keep_the_first_status_and_carry_the_second_look() -> None:
    lowered = _judged({IDS[0]: _reading(IDS[0], "not_met")})
    record = requirement_verdict_record(lowered, reason_characters=400, rows_bytes=65_536)
    assert record is not None
    rows = record["rows"]
    first = next(row for row in rows if row["requirement_id"] == IDS[0])
    assert first["verdict"] != "met"
    assert first["verifier_status"] == "satisfied"
    assert first["second_look"]["outcome"] == "not_met"
    assert "reason" not in first["second_look"] and "first_status" not in first["second_look"]
    assert first["reason"].startswith("second look:")
    others = [row for row in rows if row["requirement_id"] != IDS[0]]
    assert others and all("second_look" not in row for row in others)


# --- configuration -------------------------------------------------------------------------


@pytest.mark.parametrize("field", sorted(SECOND_LOOK_OFF))
def test_the_second_look_block_declares_every_setting(field: str) -> None:
    values = {key: value for key, value in SECOND_LOOK_OFF.items() if key != field}
    with pytest.raises(ValidationError, match="must declare every setting"):
        GenerationReferenceSecondLookSettings.model_validate(values)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mode": "maybe"}, "Input should be"),
        ({"mode": True}, "Input should be"),
        ({"template_id": "other"}, "Input should be"),
        ({"max_rows_per_call": 0}, "greater than or equal to 1"),
        ({"max_calls_per_job": 0}, "greater than or equal to 1"),
        ({"max_calls_per_job": True}, "valid integer"),
        ({"max_calls_per_job": "None"}, "valid integer"),
        ({"timeout_seconds": 0}, "greater than or equal to 1"),
        ({"timeout_seconds": 5.5}, "valid integer"),
        ({"max_reason_characters": 0}, "greater than or equal to 1"),
        ({"max_image_pixels": None}, "valid integer"),
        ({"max_image_bytes": 0}, "greater than or equal to 1"),
        ({"unexpected": 1}, "Extra inputs"),
    ],
)
def test_the_second_look_block_refuses_invalid_values(
    updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        GenerationReferenceSecondLookSettings.model_validate({**SECOND_LOOK_OFF, **updates})


def test_the_second_look_limits_have_no_source_ceiling() -> None:
    updates = {
        "max_rows_per_call": 10**6,
        "max_calls_per_job": 10**9,
        "timeout_seconds": 10**9,
        "max_reason_characters": 10**6,
        "max_image_pixels": 10**15,
        "max_image_bytes": 10**12,
    }
    parsed = _settings(**updates)
    assert {key: getattr(parsed, key) for key in updates} == updates


def _verification(**updates: Any) -> dict[str, Any]:
    return {**REFERENCE_VERIFICATION, **updates}


def test_the_second_look_needs_the_check_itself_on() -> None:
    block = {**SECOND_LOOK_OFF, "mode": "on"}
    GenerationReferenceVerificationSettings.model_validate(_verification(second_look=block))
    with pytest.raises(ValidationError, match="requires the check on"):
        GenerationReferenceVerificationSettings.model_validate(
            _verification(mode="off", second_look=block)
        )


def test_the_second_look_calls_add_to_the_check_calls_in_every_ceiling_check() -> None:
    block = {**SECOND_LOOK_OFF, "mode": "on", "max_calls_per_job": 3}
    parsed = GenerationReferenceVerificationSettings.model_validate(
        _verification(max_calls_per_job=4, second_look=block)
    )
    assert parsed.calls_per_job == 7
    off = GenerationReferenceVerificationSettings.model_validate(
        _verification(max_calls_per_job=4, second_look={**block, "mode": "off"})
    )
    assert off.calls_per_job == 4
    for first, second in ((None, 3), (4, None)):
        unlimited = GenerationReferenceVerificationSettings.model_validate(
            _verification(
                max_calls_per_job=first, second_look={**block, "max_calls_per_job": second}
            )
        )
        assert unlimited.calls_per_job is None
