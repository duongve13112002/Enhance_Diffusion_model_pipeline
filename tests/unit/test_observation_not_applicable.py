"""The verdict call's "not applicable to an image" answer (8 GB jobs c1, c3).

The planner can emit a fragment (a bare word or phrase) that names nothing a picture can show.
The 2B verdict model was never taught the not-applicable answer, so it judged such rows
"no - shown but different" and the edit call then invented an edit for them. The verdict call
now says when to answer it (``OBSERVATION_AUDIT_OBSERVE_V02``); the existing assembly turns any
not-applicable row into a review plan. No word list: the signal is the model's own answer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    ObservationType,
    Recommendation,
    RequirementStatus,
)
from image_correction.observation_audit import (
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    assemble_audit_plan,
    observation_schema,
    parse_edit_proposals,
    parse_observations,
    remove_count_offered,
    render_edit_prompt,
    render_observation_prompt,
    violated_indices,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import (
    ReconciliationOutcome,
    reconcile_audit_plan,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.test_observation_audit import ledger as fox_ledger
from tests.unit.test_observation_audit import policy

NOT_APPLICABLE = "not applicable to an image"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "observation_8gb_replays.json"
SOURCE = ImageManifestEntry(
    label="SOURCE", image_id="source-1", sha256="0" * 64, width=64, height=64
)


def _replays() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text("utf-8"))  # type: ignore[no-any-return]


def _job_ledger(job: dict[str, Any]) -> RequirementLedger:
    """The ledger of a stored job as a model authors it (A2): atomic exact quotes, stated edges."""

    prompt = job["prompt"]
    result = model_ledger(
        prompt,
        [
            model_item(
                prompt,
                row["excerpt"],
                row["kind"],
                depends_on=row["depends_on"],
            )
            for row in job["requirements"]
        ],
    )
    assert [item.text for item in result.requirements] == [
        row["excerpt"] for row in job["requirements"]
    ]
    return result


def _offered_keys(trusted: RequirementLedger, index: int, reply: dict[str, Any]) -> dict[str, Any]:
    """A stored edit reply without ``remove_count`` where the current ledger does not offer it.

    The replay predates the A2 rule (``observation_audit.remove_count_offered``, cbebd5be): a
    count removal is asked only on a ledger that carries the model's language fields and a count
    reading, which an atomic v3 fixture ledger does not. The stored model text is otherwise kept.
    """

    current = dict(reply)
    scope = current.pop("scope")
    operation = current.pop("operation")
    current["action"] = f"{scope}:{operation}" if scope == "existing_object" else scope
    if "remove_count" in current and not remove_count_offered(trusted, index, count_removal=True):
        current.pop("remove_count")
    return current


def _plan(
    job: dict[str, Any],
    *,
    not_applicable: tuple[int, ...] = (),
) -> tuple[AuditPlan, RequirementLedger]:
    """Replay a stored job; rows in ``not_applicable`` carry a SIMULATED model answer."""

    trusted = _job_ledger(job)
    verdicts = list(parse_observations(trusted, job["observations"]))
    for index in not_applicable:
        verdicts[index] = ObservationVerdict(
            RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE, "Simulated answer."
        )
    violated = violated_indices(tuple(verdicts))
    proposals = None
    if violated:
        replies = {
            key: _offered_keys(trusted, int(key[1:]), value)
            for key, value in job["edits"].items()
            if int(key[1:]) in violated
        }
        proposals = parse_edit_proposals(trusted, replies, violated, policy(), count_removal=True)
    payload = assemble_audit_plan(ledger=trusted, verdicts=tuple(verdicts), proposals=proposals)
    plan = AuditPlan.validate_payload(
        payload,
        context=AuditPlanValidationContext(original_prompt=job["prompt"], policy=policy()),
    )
    return plan, trusted


def test_observe_text_teaches_the_not_applicable_answer_once_and_without_a_word_list() -> None:
    prompt, schema = render_observation_prompt(
        ledger=fox_ledger(), original_prompt="a red fox, no hat, twilight", source=SOURCE
    )
    assert prompt.system_text.count(f'"{NOT_APPLICABLE}"') == 1
    assert "names no visible thing" in prompt.system_text
    assert OBSERVATION_AUDIT_OBSERVE_REVISION == "OBSERVATION_AUDIT_OBSERVE_V05"
    assert OBSERVATION_AUDIT_OBSERVE_REVISION in prompt.user_text
    assert OBSERVATION_AUDIT_REVISION not in prompt.user_text
    for index in range(4):
        assert NOT_APPLICABLE in schema["properties"][f"r{index}"]["properties"]["answer"]["enum"]


def test_edit_call_keeps_its_bytes_and_its_revision() -> None:
    trusted = fox_ledger()
    verdicts = parse_observations(
        trusted,
        {
            f"r{index}": {"requirement": label, "evidence": "Seen.", "answer": answer}
            for index, (label, answer) in enumerate(
                [
                    ("a red fox", "no - shown but different"),
                    ("fox", "yes - clearly shown"),
                    ("must NOT appear: no hat", "yes - it is absent"),
                    ("twilight", "yes - clearly shown"),
                ]
            )
        },
    )
    prompt, _ = render_edit_prompt(
        ledger=trusted,
        verdicts=verdicts,
        violated_indices=(0,),
        original_prompt="a red fox, no hat, twilight",
        policy=policy(),
        source=SOURCE,
    )
    assert OBSERVATION_AUDIT_REVISION in prompt.user_text
    assert OBSERVATION_AUDIT_OBSERVE_REVISION not in prompt.user_text
    assert NOT_APPLICABLE not in prompt.system_text


def test_not_applicable_answer_maps_to_the_contract_pair_for_every_kind() -> None:
    trusted = fox_ledger()
    answers = {
        f"r{index}": {"requirement": label, "evidence": "Not a picture.", "answer": NOT_APPLICABLE}
        for index, label in enumerate(["a red fox", "fox", "must NOT appear: no hat", "twilight"])
    }
    verdicts = parse_observations(trusted, answers)
    assert {(item.status, item.observation_type) for item in verdicts} == {
        (RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE)
    }
    assert observation_schema(trusted)["required"] == ["r0", "r1", "r2", "r3"]


def test_c3_fragment_row_not_applicable_ends_in_review_with_no_edit() -> None:
    job = _replays()["c3"]
    today, _ = _plan(job)
    assert today.recommendation is Recommendation.EDIT  # the junk edit this guard prevents
    plan, trusted = _plan(job, not_applicable=tuple(job["fragment_rows"]))
    assert plan.recommendation is Recommendation.REVIEW
    assert not plan.edits and not plan.regions
    assert reconcile_audit_plan(trusted, plan).outcome is ReconciliationOutcome.NEEDS_REVIEW


def test_c1_fragment_rows_not_applicable_end_in_review_with_no_edit() -> None:
    job = _replays()["c1"]
    plan, trusted = _plan(job, not_applicable=tuple(job["fragment_rows"]))
    assert plan.recommendation is Recommendation.REVIEW
    assert not plan.edits
    assert reconcile_audit_plan(trusted, plan).outcome is ReconciliationOutcome.NEEDS_REVIEW


def test_a5_real_rows_keep_their_answers_and_produce_the_one_edit() -> None:
    job = _replays()["a5"]
    assert job["fragment_rows"] == []
    plan, _ = _plan(job)
    assert plan.recommendation is Recommendation.EDIT
    assert len(plan.edits) == 1
    assert all(row.status is not RequirementStatus.NOT_APPLICABLE for row in plan.requirements)


def test_a_replay_ledger_with_a_non_atomic_item_is_refused_by_the_observation_schema() -> None:
    # R3_AUDIT_FIX_A2_TASK.md:163-167, decision 630: the model declares atomicity.
    job = _replays()["a5"]
    prompt = job["prompt"]
    refused = model_ledger(
        prompt,
        [
            model_item(
                prompt, row["excerpt"], row["kind"], depends_on=row["depends_on"], atomic=index > 0
            )
            for index, row in enumerate(job["requirements"])
        ],
    )
    codes = {item.code for item in refused.diagnostics}
    assert "planner_segment_not_atomic" in codes
    assert codes <= {"planner_segment_not_atomic", "planner_segment_uncovered"}
    assert observation_schema(_job_ledger(job))["required"]
    with pytest.raises(ObservationAuditError, match="requires a complete ledger"):
        observation_schema(refused)


def test_replayed_replies_never_carry_the_not_applicable_answer() -> None:
    # The stored replies predate the sentence: the N/A answers above are simulated, so this
    # fixture proves routing only, not that the model answers it. The GPU check G4 does.
    for job in ("a5", "c1", "c3"):
        answers = [row["answer"] for row in _replays()[job]["observations"].values()]
        assert NOT_APPLICABLE not in answers


_STATUS_PAIRS = (
    (RequirementStatus.SATISFIED, ObservationType.VISIBLE),
    (RequirementStatus.VIOLATED, ObservationType.VISIBLE),
    (RequirementStatus.UNVERIFIABLE, ObservationType.OCCLUDED),
    (RequirementStatus.NOT_APPLICABLE, ObservationType.NOT_APPLICABLE),
)


@given(
    picks=st.lists(st.integers(0, 3), min_size=4, max_size=4),
    scopes=st.lists(st.sampled_from(["whole_image", "existing_object"]), min_size=4, max_size=4),
)
def test_a_not_applicable_or_unverifiable_row_never_reaches_the_editor(
    picks: list[int], scopes: list[str]
) -> None:
    # Invariant: any plan with an unresolved row is a review plan with no edit, whatever the
    # other rows and proposals say (fail closed; the model staying silent is the only gap).
    trusted = fox_ledger()
    verdicts = tuple(ObservationVerdict(*_STATUS_PAIRS[pick], "Seen.") for pick in picks)
    proposals = {
        index: EditProposal(scope, "fox", None, "Change it.")  # type: ignore[arg-type]
        for index, scope in enumerate(scopes)
        if verdicts[index].status is RequirementStatus.VIOLATED
    }
    try:
        payload = assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)
    except ObservationAuditError:
        return
    unresolved = any(
        item.status in {RequirementStatus.NOT_APPLICABLE, RequirementStatus.UNVERIFIABLE}
        for item in verdicts
    )
    if unresolved:
        assert payload["recommendation"] == Recommendation.REVIEW.value
        assert payload["edits"] == []
    if all(item.status is RequirementStatus.NOT_APPLICABLE for item in verdicts):
        assert payload["recommendation"] == Recommendation.REVIEW.value


def test_rejected_bound_entity_backstop_stays_rejected() -> None:
    # A missing entity row must still reach the edit path ("add 2 cats" with no cat present):
    # a violated entity row with an add proposal is a supported edit, not a review.
    trusted = fox_ledger()
    verdicts = tuple(
        ObservationVerdict(*pair, "Seen.")
        for pair in (
            (RequirementStatus.SATISFIED, ObservationType.VISIBLE),
            (RequirementStatus.VIOLATED, ObservationType.NOT_OBSERVED),
            (RequirementStatus.SATISFIED, ObservationType.NOT_OBSERVED),
            (RequirementStatus.SATISFIED, ObservationType.VISIBLE),
        )
    )
    proposals = {1: EditProposal("add_missing_object", "fox", None, "Add a fox.")}
    payload = assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)
    assert payload["recommendation"] != Recommendation.UNCHANGED.value
    assert "not applicable" not in " ".join(payload["open_questions"])


@pytest.mark.parametrize("answer", ["Not applicable", "n/a", "not applicable"])
def test_near_miss_spellings_of_the_answer_are_refused(answer: str) -> None:
    trusted = fox_ledger()
    reply = {
        f"r{index}": {"requirement": label, "evidence": "Seen.", "answer": answer}
        for index, label in enumerate(["a red fox", "fox", "must NOT appear: no hat", "twilight"])
    }
    with pytest.raises(ObservationAuditError, match="not allowed"):
        parse_observations(trusted, reply)
