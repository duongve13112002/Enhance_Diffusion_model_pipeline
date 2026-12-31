"""T93 4E group G04: source ceilings that left their owners, and the widths that follow a bound.

Each test states the old value so a restored ceiling fails it. Rows that stay open are listed
in ``tasks/archive/closed-20261231/R3_T93_RATCHET_TASK.md`` under ``## Chunk 4E group G04 build``.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError
from test_knowledge_api import _client, _record, _store

from image_correction import config, observation_audit
from image_correction.auto_reference_negation_judge import (
    NEGATION_VERDICTS,
    parse_negation_verdicts,
)
from image_correction.config import RuntimeSettings
from image_correction.contracts import PLANNER_ATTEMPT_PROTOCOL_LIMIT
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.editor_concurrency_smoke import (
    ServiceResourceEvidence,
    ServiceWorkerCleanupEvidence,
)
from image_correction.knowledge_api import RetrievalRequest
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_runtime import placement_limits_from_settings
from image_correction.result_gate import (
    ADVISORY_PASS_REASONS,
    MAX_GATE_ADVISORY_CHECK_IDS,
    MAX_GATE_REASONS,
    FinalResultDecision,
    FinalResultStatus,
)
from tests.unit.test_automatic_add_config import payload

SHA = "a" * 64


def _attempts(count: int) -> tuple[PlannerAttemptEvidence, ...]:
    return tuple(
        PlannerAttemptEvidence(
            provider_id=f"planner-{index}",
            model_id="qwen35-2b",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SCHEMA_FAILURE,
            response_sha256=SHA,
        )
        for index in range(count)
    )


def _outcome(count: int) -> PreEditorOutcome:
    return PreEditorOutcome(
        status=PreEditorStatus.NEEDS_REVIEW,
        reason_codes=("planner_incomplete",),
        request_id="request-1",
        planner_attempts=_attempts(count),
    )


# correction_gate PreEditorOutcome.planner_attempts: width 3 -> the shared protocol limit (4).


def test_pre_editor_outcome_records_the_longest_protocol_attempt_sequence() -> None:
    assert PLANNER_ATTEMPT_PROTOCOL_LIMIT == 4
    outcome = _outcome(PLANNER_ATTEMPT_PROTOCOL_LIMIT)
    assert len(outcome.planner_attempts) == 4
    again = PreEditorOutcome.model_validate_json(outcome.model_dump_json())
    assert again.planner_attempts == outcome.planner_attempts


def test_pre_editor_outcome_still_refuses_above_the_protocol_limit() -> None:
    with pytest.raises(ValidationError):
        _outcome(PLANNER_ATTEMPT_PROTOCOL_LIMIT + 1)


def test_an_old_three_attempt_outcome_reads_and_serialises_unchanged() -> None:
    outcome = _outcome(3)
    dumped = json.loads(outcome.model_dump_json())
    assert len(dumped["planner_attempts"]) == 3
    assert PreEditorOutcome.model_validate(dumped) == outcome
    assert "planner_attempts" not in json.loads(_outcome(0).model_dump_json())


# editor_concurrency_smoke ServiceResourceEvidence.workers: max_length=32 removed.


def _worker(slot: int) -> dict[str, object]:
    return {
        "slot": slot,
        "generation": 1,
        "generations_reaped": 1,
        "compute_child_alive": False,
        "compute_child_reaped": True,
        "cleanup_verified": True,
        "healthy": True,
        "io_worker_alive": False,
        "last_startup_seconds": None,
        "last_inference_seconds": None,
    }


def _workers_adapter() -> TypeAdapter[tuple[ServiceWorkerCleanupEvidence, ...]]:
    field = ServiceResourceEvidence.model_fields["workers"]
    annotation = Annotated[field.annotation, *field.metadata]  # type: ignore[valid-type]
    return TypeAdapter(annotation)  # type: ignore[misc,arg-type]


@pytest.mark.parametrize("count", [1, 32, 33, 64, 200])
def test_worker_evidence_holds_every_deployed_worker(count: int) -> None:
    parsed = _workers_adapter().validate_python([_worker(slot) for slot in range(count)])
    assert len(parsed) == count


def test_worker_evidence_still_refuses_an_empty_worker_list() -> None:
    with pytest.raises(ValidationError):
        _workers_adapter().validate_python([])


# result_gate FinalResultDecision.advisory_check_ids: 512 -> requirement bound + preservation bound.


def _advisory(count: int) -> FinalResultDecision:
    return FinalResultDecision(
        status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        reason_codes=ADVISORY_PASS_REASONS,
        candidate_retained_sha256=SHA,
        independent_visual_evidence=True,
        trusted_visual_evidence=True,
        advisory_check_ids=tuple(f"check-{index}" for index in range(count)),
    )


def test_advisory_ids_hold_the_union_of_requirement_and_preservation_ids() -> None:
    assert MAX_GATE_ADVISORY_CHECK_IDS == 2 * MAX_GATE_REASONS == 1_024
    for count in (1, MAX_GATE_REASONS, MAX_GATE_REASONS + 1, MAX_GATE_ADVISORY_CHECK_IDS):
        assert len(_advisory(count).advisory_check_ids) == count


def test_advisory_ids_refuse_above_the_union_bound() -> None:
    with pytest.raises(ValidationError):
        _advisory(MAX_GATE_ADVISORY_CHECK_IDS + 1)


def test_an_old_advisory_decision_reads_and_serialises_unchanged() -> None:
    decision = _advisory(2)
    dumped = decision.model_dump()
    assert dumped["advisory_check_ids"] == ("check-0", "check-1")
    assert FinalResultDecision.model_validate(dumped) == decision


# auto_reference_negation_judge: a long reason no longer refuses the whole reply.


def _reply(reason: object, *, verdict: str | None = None) -> str:
    return json.dumps(
        {
            "request_sha256": SHA,
            "verdicts": [
                {
                    "keyword_id": "k1",
                    "verdict": verdict or NEGATION_VERDICTS[0],
                    "reason": reason,
                }
            ],
        }
    )


@pytest.mark.parametrize("length", [1, 512, 513, 600, 5_000])
def test_negation_reply_with_a_long_reason_keeps_its_verdict(length: int) -> None:
    parsed = parse_negation_verdicts(_reply("r" * length), ("k1",), SHA)
    assert parsed == {"k1": NEGATION_VERDICTS[0]}


@pytest.mark.parametrize("reason", ["", "   ", None, 7, ["x"]])
def test_negation_reply_still_refuses_an_absent_or_blank_reason(reason: object) -> None:
    assert parse_negation_verdicts(_reply(reason), ("k1",), SHA) is None


def test_negation_reply_still_refuses_an_unknown_verdict_and_an_oversized_reply() -> None:
    assert parse_negation_verdicts(_reply("why", verdict="not-a-verdict"), ("k1",), SHA) is None
    assert parse_negation_verdicts(_reply("r" * 70_000), ("k1",), SHA) is None


@given(
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=3_000
    ).filter(lambda text: bool(text.strip()))
)
def test_negation_reply_accepts_any_non_blank_reason_below_the_reply_bound(reason: str) -> None:
    assert parse_negation_verdicts(_reply(reason), ("k1",), SHA) == {"k1": NEGATION_VERDICTS[0]}


# knowledge_api RetrievalRequest.language (64) and the record list search (1,024).


def _retrieval(language: object) -> dict[str, object]:
    return {
        "requirementId": "requirement-1",
        "query": "a query",
        "language": language,
        "domain": "other",
        "limit": 1,
    }


@pytest.mark.parametrize("length", [1, 64, 65, 4_096])
def test_retrieval_language_has_no_source_width(length: int) -> None:
    assert len(RetrievalRequest.model_validate(_retrieval("x" * length)).language) == length


@pytest.mark.parametrize("language", ["", None, 5])
def test_retrieval_language_is_still_required_and_non_empty(language: object) -> None:
    with pytest.raises(ValidationError):
        RetrievalRequest.model_validate(_retrieval(language))


def test_record_search_accepts_a_term_above_the_old_width(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    client = _client(store)
    content = _record("publisher-imported", name="Imported").model_dump_json() + "\n"
    imported = client.post(
        "/knowledge-v1/imports",
        json={"content": content},
        headers={"Idempotency-Key": "g04-import"},
    )
    assert imported.status_code == 200

    hit = client.get("/knowledge-v1/records", params={"search": "Imported"})
    assert hit.status_code == 200 and hit.json()["total"] == 1
    for length in (1_024, 1_025, 2_000):
        miss = client.get("/knowledge-v1/records", params={"search": "q" * length})
        assert miss.status_code == 200, length
        assert miss.json()["total"] == 0


# config.py PlacementPlanningSettings.max_placements_per_audit and observation_audit
# PlacementLimits: the source ceiling 8 (``PLACEMENT_GROUPS_WIRE_BOUND``,
# ``MAX_PLACEMENT_GROUPS``) is gone; ``one_kind_per_f4_attestation`` refuses any value but 1.
def _placement_profile(value: object) -> dict[str, Any]:
    data = payload()
    data["placement_planning"]["max_placements_per_audit"] = value
    return data


def test_the_placement_group_ceiling_constants_are_gone() -> None:
    assert not hasattr(observation_audit, "MAX_PLACEMENT_GROUPS")
    assert not hasattr(config, "PLACEMENT_GROUPS_WIRE_BOUND")


@pytest.mark.parametrize("value", [9, 100, 10_000])
def test_a_group_count_above_the_old_ceiling_is_refused_by_name_not_clamped(value: int) -> None:
    with pytest.raises(ValueError, match=rf"max_placements_per_audit {value} is not implemented"):
        RuntimeSettings.model_validate(_placement_profile(value))


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "1", None])
def test_an_invalid_or_absent_group_count_is_refused(value: object) -> None:
    with pytest.raises(ValueError, match="max_placements_per_audit"):
        RuntimeSettings.model_validate(_placement_profile(value))
    data = payload()
    del data["placement_planning"]["max_placements_per_audit"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_the_one_group_profile_value_still_loads_and_reaches_the_limits() -> None:
    loaded = RuntimeSettings.model_validate(_placement_profile(1)).placement_planning
    assert loaded is not None
    limits = placement_limits_from_settings(loaded)
    assert limits is not None and limits.max_placements_per_audit == 1
    # The runtime limits object takes a larger value than the old ceiling (the profile rule,
    # not a source constant, is what keeps the human path at one kind).
    assert replace(limits, max_placements_per_audit=9).max_placements_per_audit == 9
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="integer of at least 1"):
            replace(limits, max_placements_per_audit=bad)
