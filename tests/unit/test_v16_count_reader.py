"""Offline count-reader controls using labelled model replies."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
from image_correction.audit_plan import (
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    NegationJudgeReply,
    run_negation_judgement,
)
from image_correction.claude_schema import project_claude_response_schema
from image_correction.count_reader import CountReader, count_targets
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from tests.unit.test_missing_object_placement import make_ledger
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_binding import replay_cases

MODEL = "claude-haiku-5-5"


class ReaderDouble:
    def __init__(self, defect: str) -> None:
        self.defect = defect
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **call: Any) -> NegationJudgeReply:
        self.calls.append(call)
        request = json.loads(call["user_text"])
        projected = project_claude_response_schema(call["response_schema"])
        assert "counts" in projected["required"]
        ids = [row["keyword_id"] for row in request["keywords"]]
        proof: dict[str, Any] = {
            "basis": "removed",
            "value": 1,
            "unit": "single",
            "quantity_quote": "one",
            "noun_quote": "birds",
        }
        if self.defect == "bool":
            proof["value"] = True
        elif self.defect == "range":
            proof["unit"] = "range"
        elif self.defect == "span":
            proof["quantity_quote"] = "of"
        elif self.defect == "wrong_basis":
            proof["basis"] = "total"
        elif self.defect == "wrong_value":
            proof["value"] = 99
        counts = [{"count_id": "C1", "reading": None if self.defect == "abstain" else proof}]
        if self.defect == "duplicate":
            counts *= 2
        elif self.defect == "unknown":
            counts[0]["count_id"] = "invented"
        body = json.dumps(
            {
                "request_sha256": request["request_sha256"],
                "count_request_sha256": (
                    "0" * 64 if self.defect == "stale" else request["count_request_sha256"]
                ),
                "verdicts": [
                    {"keyword_id": item, "verdict": "affirmed", "reason": "fixture"} for item in ids
                ],
                "counts": counts,
            }
        )
        return NegationJudgeReply(
            body,
            hashlib.sha256(body.encode()).hexdigest(),
            MODEL,
            None if self.defect == "identity" else MODEL,
        )


def _ledger(case: int, *, value: int = 1) -> tuple[str, Any]:
    _, raw, _, body, _ = replay_cases()[case]
    if case == 2:
        body["requirements"][2]["count_value"] = value
    ledger = ledger_from_planner_payload(
        original=env(raw),
        enhanced=None,
        payload=decode_planner_reply(body, "v16"),
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
        stage_count_review=True,
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    return raw, ledger


@pytest.mark.parametrize("questions_present", [False, True])
@pytest.mark.parametrize(
    "defect",
    [
        "none",
        "bool",
        "range",
        "span",
        "wrong_basis",
        "wrong_value",
        "abstain",
        "duplicate",
        "unknown",
        "stale",
        "identity",
    ],
)
def test_cnt_02_reader_coalescing_and_authority(questions_present: bool, defect: str) -> None:
    raw, ledger = _ledger(2, value=99 if defect == "wrong_value" else 1)
    (claim,) = ledger.bound_edit_counts
    idx = next(i for i, row in enumerate(ledger.requirements) if row.id == claim.requirement_id)
    affirmative = ledger.requirements[-1]
    questions = (
        (NegationQuestion(affirmative.id, affirmative.text, (affirmative.text,)),)
        if questions_present
        else ()
    )
    double = ReaderDouble("none" if defect == "wrong_value" else defect)
    reader = CountReader(
        double,
        prompt=raw,
        job_id="job",
        model=MODEL,
        targets=count_targets(ledger),
        max_reply_bytes=65536,
    )
    result = run_negation_judgement(
        reader,
        questions=questions,
        request_text=raw,
        ledger=ledger,
        timeout_seconds=12.0,
        owner_run_id="job.auto-reference-negation",
        count_enabled=True,
    )
    assert len(double.calls) == result.calls == 1
    (call,) = double.calls
    assert call["timeout_seconds"] == 12.0
    sent = json.loads(call["user_text"])
    assert sent["request_text"] == raw
    assert "value" not in sent["count_targets"][0]
    assert bool(sent["keywords"]) == questions_present
    assert bool(sent["requirements"]) == questions_present
    if questions_present and defect != "identity":
        assert result.verdicts == {affirmative.id: "affirmed"}
    empty = run_negation_judgement(
        reader,
        questions=questions,
        request_text=raw,
        ledger=ledger,
        timeout_seconds=12.0,
        owner_run_id="job.auto-reference-negation",
        count_enabled=True,
    )
    assert empty.failure == "vlm_count_reader_already_attempted" and len(double.calls) == 1
    audit = assemble_audit_plan(
        ledger=ledger,
        verdicts=tuple(
            ObservationVerdict(
                RequirementStatus.VIOLATED if i == idx else RequirementStatus.SATISFIED,
                ObservationType.VISIBLE,
                "fixture",
            )
            for i in range(len(ledger.requirements))
        ),
        proposals={
            idx: EditProposal(
                "existing_object",
                "birds",
                EditOperationKind.REMOVE,
                "edit",
                claim.value,
                "birds",
                (0.1, 0.2, 0.7, 0.8),
            )
        },
        original_prompt=raw,
        count_verdicts=reader.verdicts if result.failure is None else (),
    )
    if defect == "none":
        assert audit["edits"] and audit["regions"][0]["selection_count"] == 1
    else:
        assert not audit["edits"] and audit["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]


def test_remove_all_needs_no_numeric_verdict() -> None:
    raw, ledger = _ledger(4)
    assert not count_targets(ledger) and ledger.source_selectors[0].remove_count is None
    (selector,) = ledger.source_selectors
    index = next(i for i, row in enumerate(ledger.requirements) if row.id == selector.edit_carrier)
    statuses = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == index else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    proposal = EditProposal(
        "existing_object",
        "all the people",
        EditOperationKind.REMOVE,
        "Remove all the people.",
        source_selector_box=(0.1, 0.2, 0.7, 0.8),
    )
    plan = assemble_audit_plan(
        ledger=ledger, verdicts=statuses, proposals={index: proposal}, original_prompt=raw
    )
    assert plan["recommendation"] == "edit"
    assert plan["regions"][0]["selection"] != "count"
    unsafe = assemble_audit_plan(
        ledger=ledger,
        verdicts=statuses,
        original_prompt=raw,
        proposals={index: replace(proposal, remove_count=1, target_quote="people")},
    )
    assert unsafe["open_questions"] == [EDIT_COUNT_VERDICT_REQUIRED]


@pytest.mark.parametrize("revision", ["5", "6"])
def test_preservation_count_does_not_authorize_or_block_unrelated_edit(revision: str) -> None:
    raw = "Keep three cups. Brighten the room."
    ledger = make_ledger(
        raw,
        [("entity", "cups"), ("count", "Keep three cups"), ("global", "Brighten the room")],
        participants={1: (0,)},
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    keep = next(row for row in ledger.requirements if row.kind is RequirementKind.COUNT)
    assert keep.source.start is not None and keep.source.end is not None
    record = LanguageFieldsRecord(
        max_quote_characters=64,
        items=(
            LanguageItemRecord(
                item=0,
                segment=0,
                status="ok",
                count=LanguageCountRecord(
                    noun_quote="cups",
                    basis="total",
                    value=3,
                    unit="single",
                    digit_bound=False,
                    start=keep.source.start,
                    end=keep.source.end,
                ),
            ),
        ),
        shapes=(),
    )
    ledger = ledger.model_copy(
        update={"planner_payload_version": revision, "language_fields": record}
    )
    statuses = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED
            if row.kind is RequirementKind.GLOBAL
            else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for row in ledger.requirements
    )
    light = next(
        i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.GLOBAL
    )
    keep_index = ledger.requirements.index(keep)
    proposals = {light: EditProposal("whole_image", "scene", None, "Brighten the room.")}
    plan = assemble_audit_plan(
        ledger=ledger, verdicts=statuses, proposals=proposals, original_prompt=raw
    )
    assert plan["recommendation"] == "edit" and len(plan["edits"]) == 1
    statuses = tuple(
        replace(status, status=RequirementStatus.VIOLATED) if i == keep_index else status
        for i, status in enumerate(statuses)
    )
    unsafe = assemble_audit_plan(
        ledger=ledger,
        verdicts=statuses,
        proposals={
            **proposals,
            keep_index: EditProposal("needs_human", "cups", None, "Review cups."),
        },
        original_prompt=raw,
    )
    assert unsafe["recommendation"] == "review"
    assert EDIT_COUNT_VERDICT_REQUIRED not in unsafe["open_questions"]
