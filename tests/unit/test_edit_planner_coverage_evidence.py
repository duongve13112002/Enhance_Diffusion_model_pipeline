"""edplan: undeclared edit text is named by offsets, fed back to the repair and captured.

Every reply below is a labelled RECONSTRUCTION of the recorded Haiku reply of
``runs/corrections-8071/lr779-edit-obj-01-r6-edit-obj-01`` (its planning-evidence detail: three
rows, no row for ``Add`` or ``a``). The raw reply was never stored (capture was off), so the
rows are rebuilt from the recorded kinds, change kinds and spans; the transport is a scripted
test double. Nothing here is evidence of a live model.
"""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import PlannerFailureCapture
from image_correction.planner_failure_replay import load_saved_reply, replay_saved_reply
from image_correction.prompt_segments import PromptSegment
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerIssue,
    RequirementPlannerPayload,
    _uncovered_runs,
    analyse_planner_reply,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    _feedback_text,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

PROMPT = "Add a small potted plant on the windowsill."


def _row(excerpt: str, kind: str, role: str = "final", **fields: Any) -> dict[str, Any]:
    return {
        "segment": 0,
        "excerpt": excerpt,
        "kind": kind,
        "atomic": True,
        "change_kind": "attribute",
        "role": role,
        "left_context": "",
        "right_context": "",
        **fields,
    }


def _reply(plant: str, *extra: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "non_visual": [],
        "source_selectors": [],
        "requirements": [
            _row(plant, "entity", change_kind="object_add"),
            _row("windowsill", "entity", change_kind="layout"),
            _row(
                "on the windowsill",
                "relation",
                change_kind="object_add",
                negative_target="none",
                depends_on=[0, 1],
            ),
            *extra,
        ],
        **fields,
    }


# The recorded shape: the article left out of the entity span and no row for the command word.
RECORDED_R6 = _reply("small potted plant")
VERB_AS_NON_VISUAL = _reply(
    "a small potted plant",
    non_visual=[{"segment": 0, "excerpt": "Add", "left_context": "", "right_context": " a small"}],
)
VERB_AS_PLAIN_EVENT = _reply(
    "a small potted plant",
    _row("Add", "event", change_kind="object_add", negative_target="none", depends_on=[0]),
)


def _analyse(body: dict[str, Any]) -> Any:
    return analyse_planner_reply(
        env(PROMPT), RequirementPlannerPayload.model_validate(body), edit_instruction=True
    )


def test_the_recorded_reply_names_the_undeclared_text_by_offsets() -> None:
    analysis = _analyse(RECORDED_R6)
    detail = analysis.detail
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    # ``Add`` (0-3) and the article ``a`` (4-5) sit in one run: trimmed to "Add a".
    assert [(u.segment, u.start, u.end) for u in detail.uncovered] == [(0, 0, 5)]
    assert detail.uncovered_count == 1
    (issue,) = detail.issues
    assert (issue.code, issue.start, issue.end) == ("segment_uncovered", 0, 5)
    assert PROMPT[issue.start : issue.end] == "Add a"
    # The legacy counter only counts the retired ``words_uncovered`` issue.
    assert analysis.evidence_fields()["uncovered_word_segment_count"] == 0


def test_two_separate_gaps_are_two_runs_and_the_issue_spans_their_extent() -> None:
    body = _reply("small potted plant")
    body["requirements"] = [body["requirements"][0]]
    analysis = _analyse(body)
    assert [(u.start, u.end) for u in analysis.detail.uncovered] == [(0, 5), (25, 42)]
    assert PROMPT[25:42] == "on the windowsill"
    assert analysis.detail.uncovered_count == 2
    (issue,) = analysis.detail.issues
    assert (issue.start, issue.end) == (0, 42)


def test_the_feedback_offsets_are_relative_to_the_segment_start() -> None:
    raw = "First one. Add a thing."
    issue = PlannerIssue("segment_uncovered", 1, "x", spans=((11, 16),))
    text = _feedback_text(issue, {}, raw=raw, segment_starts={0: 0, 1: 11})
    assert "'Add a' (characters 0-5)" in text
    shifted = _feedback_text(issue, {}, raw=raw, segment_starts={0: 0, 1: 7})
    assert "(characters 4-9)" in shifted


def test_joining_the_article_leaves_exactly_the_command_word() -> None:
    body = _reply("a small potted plant")
    detail = _analyse(body).detail
    assert [(u.start, u.end) for u in detail.uncovered] == [(0, 3)]


@pytest.mark.parametrize("body", [VERB_AS_NON_VISUAL, VERB_AS_PLAIN_EVENT])
def test_each_legal_home_of_the_command_word_covers_it(body: dict[str, Any]) -> None:
    analysis = _analyse(body)
    assert analysis.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert analysis.detail.uncovered == () and analysis.detail.uncovered_count == 0


def test_a_reply_that_never_lacked_text_records_no_run() -> None:
    assert (
        analyse_planner_reply(
            env("Zebra"), RequirementPlannerPayload.model_validate(_zebra()), edit_instruction=True
        ).detail.uncovered
        == ()
    )


def _zebra() -> dict[str, Any]:
    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "non_visual": [],
        "source_selectors": [],
        "requirements": [_row("Zebra", "entity", change_kind="object_add")],
    }


# ------------------------------------------------------------------ the invariant (property)


@st.composite
def _case(draw: st.DrawFn) -> tuple[str, int, int, list[tuple[int, int]]]:
    raw = draw(st.text(alphabet="ab 1.,é\n", min_size=0, max_size=24))
    start = draw(st.integers(0, len(raw)))
    end = draw(st.integers(start, len(raw)))
    spans = draw(
        st.lists(
            st.tuples(st.integers(0, len(raw)), st.integers(0, len(raw))).map(
                lambda pair: (min(pair), max(pair))
            ),
            max_size=6,
        )
    )
    return raw, start, end, sorted(span for span in spans if span[0] < span[1])


@given(_case())
def test_runs_are_exactly_the_alphanumerics_no_declared_span_covers(
    case: tuple[str, int, int, list[tuple[int, int]]],
) -> None:
    raw, start, end, evidence = case
    segment = PromptSegment(
        index=0, locator="s0", start=start, end=end, text=raw[start:end], declared_kind=None
    )
    runs = _uncovered_runs(raw, segment, evidence)
    covered = {i for a, b in evidence for i in range(a, b)}
    expected = {i for i in range(start, end) if raw[i].isalnum() and i not in covered}
    inside = {i for a, b in runs for i in range(a, b) if raw[i].isalnum()}
    assert inside == expected
    for a, b in runs:
        assert start <= a < b <= end and raw[a].isalnum() and raw[b - 1].isalnum()
        assert not any(i in covered for i in range(a, b) if raw[i].isalnum())
    assert runs == tuple(sorted(runs)) and all(x[1] <= y[0] for x, y in pairwise(runs))


# ------------------------------------------------------------------ the repair feedback


def _repair_prompt(issues: tuple[PlannerIssue, ...]) -> Any:
    return render_requirement_planner_prompt_for_envelopes(
        env(PROMPT),
        None,
        source_image=None,
        edit_instruction=True,
        attempt=PlannerAttemptKind.REPAIR,
        previous_content=json.dumps(RECORDED_R6),
        feedback=issues,
        wire_revision="v16",
    )


def test_the_repair_feedback_quotes_the_undeclared_text_and_names_the_legal_homes() -> None:
    issues = _analyse(RECORDED_R6).issues
    problems = json.loads(_repair_prompt(issues).user_text)["problems"]
    assert len(problems) == 1
    assert "'Add a' (characters 0-5)" in problems[0]
    assert "non_visual" in problems[0] and "widen an adjacent item's excerpt" in problems[0]


def test_feedback_without_offsets_keeps_the_generic_text() -> None:
    issue = PlannerIssue("segment_uncovered", 0, "No model coverage evidence.")
    (problem,) = json.loads(_repair_prompt((issue,)).user_text)["problems"]
    assert "model coverage is missing or incomplete" in problem


def test_the_feedback_is_bounded_and_the_offsets_stay_exact() -> None:
    words = [f"w{i}" for i in range(8)]
    raw = " ".join(words) + " " + " ".join(f"v{i}" for i in range(12))
    spans: list[tuple[int, int]] = []
    cursor = 0
    for word in raw.split(" "):
        spans.append((cursor, cursor + len(word)))
        cursor += len(word) + 1
    issue = PlannerIssue("segment_uncovered", 0, "x", spans=tuple(spans))
    prompt = render_requirement_planner_prompt_for_envelopes(
        env(raw),
        None,
        source_image=None,
        edit_instruction=True,
        attempt=PlannerAttemptKind.REPAIR,
        previous_content="{}",
        feedback=(issue,),
        wire_revision="v16",
    )
    (problem,) = json.loads(prompt.user_text)["problems"]
    assert problem.count("(characters ") == 8
    assert "'w0' (characters 0-2)" in problem and "'w7' (characters 21-23)" in problem
    assert "'v0'" not in problem


def test_the_edit_system_text_states_the_coverage_rule_only_for_v16_edit_jobs() -> None:
    def system(edit: bool, wire: str) -> str:
        return _render(edit, wire).system_text

    def _render(edit: bool, wire: str) -> Any:
        return render_requirement_planner_prompt_for_envelopes(
            env(PROMPT),
            None,
            source_image=None,
            edit_instruction=edit,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            wire_revision=wire,  # type: ignore[arg-type]
        )

    rule = "every letter and digit lies inside a requirement excerpt or a non_visual row"
    assert rule in system(True, "v16")
    assert rule not in system(False, "v16")
    assert rule not in system(True, "v15")
    # Both edit and generation texts share the updated clarification sentence.
    assert _render(True, "v16").prompt_revision == "REQUIREMENT_LEDGER_V46"
    assert _render(False, "v16").prompt_revision == "REQUIREMENT_LEDGER_V45"


# ------------------------------------------------------------------ the capture


def _edit_service(provider: ScriptedProvider, capture: PlannerFailureCapture | None) -> Any:
    return make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        failure_capture=capture,
        wire_revision="v16",
    )


def _edit_invocation() -> Any:
    base = invocation(raw=PROMPT)
    return base.model_copy(update={"edit_instruction": True, "enhanced_prompt": None})


def _folder(root: Path) -> list[Path]:
    folder = root / "runs/planner-schema-failures"
    return sorted(folder.glob("*.json")) if folder.exists() else []


@pytest.mark.asyncio
async def test_a_schema_valid_reply_that_fails_coverage_is_saved_and_replayable(
    tmp_path: Path,
) -> None:
    text = json.dumps(RECORDED_R6)
    capture = PlannerFailureCapture(ProjectPaths(tmp_path), "./runs/planner-schema-failures")
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [text, text])
    result = await _edit_service(provider, capture).plan(_edit_invocation())
    first = result.ledger.planner_attempts[0]
    assert first.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert first.schema_failure_capture == "written"
    (path,) = _folder(tmp_path)
    saved = load_saved_reply(path.read_bytes())
    assert saved.response_text == text
    assert saved.coverage_issue_codes == ("segment_uncovered",)
    assert saved.planner_payload_version == "6" and saved.attempt == "first"
    record = json.loads(path.read_bytes())
    assert record["classification"] is None and record["path"] == "local"
    report = replay_saved_reply(saved, max_response_bytes=1_000_000)
    assert report.category == "valid" and "segment_uncovered" in (report.note or "")


@pytest.mark.asyncio
async def test_the_switch_off_writes_nothing_and_leaves_the_evidence_alone(
    tmp_path: Path,
) -> None:
    text = json.dumps(RECORDED_R6)
    off = await _edit_service(ScriptedProvider(PlannerProviderKind.LOCAL, [text, text]), None).plan(
        _edit_invocation()
    )
    assert all(a.schema_failure_capture is None for a in off.ledger.planner_attempts)
    assert _folder(tmp_path) == []


@pytest.mark.asyncio
async def test_a_trusted_reply_is_never_saved(tmp_path: Path) -> None:
    capture = PlannerFailureCapture(ProjectPaths(tmp_path), "./runs/planner-schema-failures")
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(VERB_AS_NON_VISUAL)])
    result = await _edit_service(provider, capture).plan(_edit_invocation())
    assert result.ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.SUCCEEDED
    assert result.ledger.planner_attempts[0].schema_failure_capture is None
    assert _folder(tmp_path) == []
