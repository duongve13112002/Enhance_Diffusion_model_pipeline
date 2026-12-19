"""T-LANG-MODEL-FIRST S2: the ledger carry and the second reader reach the runtime.

``max_quote_characters`` is the bound the planner service judges every quote with and the ledger
records; ``reviewed_second_reader`` is read by the reviewed fork (one bounded judge call) and by the
auto-reference stage (the verdicts of the judge it already asked). Replies are scripted wire text
and the judge is a labelled double; nothing here is live evidence.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import hashlib
import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_negation_judge import (
    NegationJudgeReply,
    NegationRun,
    run_reviewed_second_reader,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.config import RequirementPlannerSettings
from image_correction.correction_review_operator import (
    OperatorReviewError,
    require_reviewed_second_reader,
)
from image_correction.language_fields import (
    AuthorityScope,
    ReaderVerdict,
    ledger_segment_decisions,
    reader_verdict,
    requirement_segments,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.requirement_ledger import (
    LanguageFieldsRecord,
    LanguageShapeRecord,
    RequirementLedger,
)
from image_correction.requirement_planner import PlannerProviderKind
from tests.config_factories import make_requirement_planner_service
from tests.support.reviewed_fork_profile import MIXED_SPAN_TEST_KEYS, READER_CAP_TEST_KEY
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

ROOT = Path(__file__).resolve().parents[2]


def reply(**overrides: Any) -> str:
    """The default-prompt reply ("A red fox with exactly two tails and no hat.") with fields."""

    items: list[dict[str, Any]] = [
        {"segment": 0, "kind": "entity", "excerpt": "fox", "polarity": "affirmative"},
        {"segment": 0, "kind": "attribute", "excerpt": "red fox", "polarity": "affirmative"},
        {
            "segment": 0,
            "kind": "count",
            "excerpt": "exactly two tails",
            "polarity": "affirmative",
            "count_basis": "total",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "tails",
        },
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "no hat",
            "polarity": "negative",
            "negation_quote": "no",
            "negative_target": 4,
        },
        {
            "segment": 0,
            "kind": "entity",
            "excerpt": "hat",
            "polarity": "negative",
            "negation_quote": "hat",
        },
    ]
    for index, item in enumerate(items):
        item["atomic"] = True
        if item["kind"] == "negative":
            item["depends_on"] = [4]
        elif item["kind"] != "entity":
            item["depends_on"] = [0] if index == 1 else []
            item["negative_target"] = "none"
    items[3].update(overrides)
    return json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": True,
            "stage": "requirement_planning",
            "requirements": items,
            "non_visual": [{"segment": 0, "excerpt": "A"}, {"segment": 0, "excerpt": "with"}],
        }
    )


def plan(
    text: str, *, mode: str = "required", bound: int | None = 64
) -> tuple[RequirementLedger, Any]:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [text])
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        timeout_seconds=30.0,
        language_fields_mode=mode,
        language_fields_max_quote_characters=bound,
    )
    result = asyncio.run(service.plan(invocation()))
    assert result.ledger is not None
    return result.ledger, provider


# Imports may occur inside an async test; the joined worker owns its event loop.
with ThreadPoolExecutor(max_workers=1) as _fixture_executor:
    BASE_LEDGER: RequirementLedger = _fixture_executor.submit(plan, reply()).result()[0]
BARE_LEDGER: RequirementLedger = BASE_LEDGER.model_copy(update={"language_fields": None})


# ---- ledger carry (max_quote_characters) -------------------------------------------------------


def test_a_required_reply_leaves_its_structure_verdict_on_the_ledger() -> None:
    ledger, _ = plan(reply())
    record = ledger.language_fields
    assert record is not None and record.max_quote_characters == 64
    # Five rows: the v4 reply also states the excluded ``hat`` entity its negative targets.
    assert [item.status for item in record.items] == ["ok"] * 5
    assert [(item.segment, item.shape) for item in record.shapes] == [(0, "removal_only")]
    # The record is part of the ledger digest once present and absent from an ``off`` dump.
    assert ledger.sha256 != ledger.model_copy(update={"language_fields": None}).sha256
    assert "language_fields" not in ledger.model_copy(update={"language_fields": None}).model_dump()


def test_the_profile_bound_decides_a_quote_and_the_record_names_it() -> None:
    wide, _ = plan(reply(), bound=5)
    assert wide.language_fields is not None
    assert [item.status for item in wide.language_fields.items] == ["ok"] * 5
    narrow, _ = plan(reply(), bound=2)
    assert narrow.language_fields is not None and narrow.language_fields.max_quote_characters == 2
    refused = [item for item in narrow.language_fields.items if item.status == "refused"]
    assert [item.item for item in refused] == [2, 4]
    assert all(item.reasons for item in refused)
    assert [item.shape for item in narrow.language_fields.shapes] == ["refused"]


def test_an_off_service_carries_no_record_and_keeps_the_ledger_bytes() -> None:
    ledger, _ = plan(_strip(reply()), mode="off", bound=None)
    assert ledger.language_fields is None
    assert "language_fields" not in ledger.model_dump()
    assert "language_fields" not in ledger.model_dump_json()


def test_unrequested_model_fields_refuse_as_schema_failure_instead_of_crashing() -> None:
    from image_correction.requirement_ledger import PlannerAttemptOutcome
    from image_correction.requirement_planner import PlannerServiceDecision

    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [reply(), reply()])
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        local_attempts=2,
        max_attempts=2,
        language_fields_mode="off",
        language_fields_max_quote_characters=None,
    )
    result = asyncio.run(service.plan(invocation()))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.ledger.requirements
    assert len(result.ledger.planner_attempts) == 2
    assert all(
        attempt.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
        and attempt.schema_error_category == "payload_validation"
        for attempt in result.ledger.planner_attempts
    )


def _strip(text: str) -> str:
    payload = json.loads(text)
    for item in payload["requirements"]:
        for name in (
            "polarity",
            "negation_quote",
            "count_basis",
            "count_value",
            "count_unit",
            "count_noun_quote",
        ):
            item.pop(name, None)
        item.pop("count_quote", None)
    return json.dumps(payload)


@pytest.mark.parametrize(
    ("mode", "bound"),
    [("required", None), ("off", 64), ("required", 0), ("required", -3), ("required", True)],
)
def test_the_service_refuses_a_bound_that_does_not_belong_to_its_mode(
    mode: str, bound: Any
) -> None:
    with pytest.raises(ValueError, match="language_fields_max_quote_characters"):
        make_requirement_planner_service(
            primary=object(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
            language_fields_mode=mode,
            language_fields_max_quote_characters=bound,
        )


def test_the_runtime_passes_the_profile_bound_to_the_service() -> None:
    tree = ast.parse((ROOT / "src/image_correction/requirement_runtime.py").read_text("utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "RequirementPlannerService"
    ]
    assert calls and all(
        "language_fields_max_quote_characters" in {key.arg for key in call.keywords}
        for call in calls
    )


# ---- second reader: pure rules -----------------------------------------------------------------


def test_reader_verdict_affirms_only_when_every_requirement_is_affirmed() -> None:
    assert reader_verdict({"a": "affirmed", "b": "affirmed"}, ["a", "b"]) is ReaderVerdict.AFFIRMED
    assert reader_verdict({"a": "affirmed", "b": "negated"}, ["a", "b"]) is ReaderVerdict.NEGATED
    for verdicts in ({"a": "affirmed"}, {"a": "affirmed", "b": "unknown"}, {}, None):
        assert reader_verdict(verdicts, ["a", "b"]) is ReaderVerdict.ABSENT
    assert reader_verdict({"a": "affirmed"}, []) is ReaderVerdict.ABSENT


def carrying(ledger: RequirementLedger, shape: str, *, identities: list[tuple[str, str]]) -> Any:
    record = LanguageFieldsRecord(
        max_quote_characters=64,
        items=(),
        shapes=(LanguageShapeRecord(segment=0, shape=cast(Any, shape)),),
    )
    attempts = tuple(
        ledger.planner_attempts[0].model_copy(update={"provider_id": p, "model_id": m})
        for p, m in identities
    )
    return ledger.model_copy(update={"language_fields": record, "planner_attempts": attempts})


@given(
    shape=st.sampled_from(["affirmative", "removal_only", "unproven", "refused"]),
    answers=st.lists(
        st.sampled_from(["affirmed", "negated", "unknown", None]),
        min_size=len(BASE_LEDGER.requirements),
        max_size=len(BASE_LEDGER.requirements),
    ),
    unplaced=st.sets(st.integers(min_value=0, max_value=len(BASE_LEDGER.requirements) - 1)),
    produced=st.lists(st.sampled_from(["a", "b"]), min_size=1, max_size=3),
    listed=st.sets(st.sampled_from(["a", "b"])),
)
def test_non_removal_authority_implies_every_condition(
    shape: str,
    answers: list[str | None],
    unplaced: set[int],
    produced: list[str],
    listed: set[str],
) -> None:
    ledger = BASE_LEDGER
    ids = [item.id for item in ledger.requirements]
    marked = carrying(ledger, shape, identities=[("p", name) for name in produced])
    decision = ledger_segment_decisions(
        marked,
        mode="required",
        listed={("p", name) for name in listed},
        requirement_segments={name: 0 for index, name in enumerate(ids) if index not in unplaced},
        verdicts={name: answer for name, answer in zip(ids, answers, strict=True) if answer},
    )[0]
    if decision.scope is AuthorityScope.NON_REMOVAL:
        assert shape == "affirmative"
        assert len(set(produced)) == 1 and set(produced) <= listed
        assert not unplaced
        assert all(answer == "affirmed" for answer in answers)


def test_an_unplaced_negated_requirement_denies_the_segment_non_removal_authority() -> None:
    """S1: a requirement without a segment must not be silently left out of the reader fold."""

    reqs = list(BASE_LEDGER.requirements)
    last = reqs[-1]
    unlocated = last.model_copy(
        update={"source": last.source.model_copy(update={"start": None, "end": None})}
    )
    marked = carrying(BARE_LEDGER, "affirmative", identities=[("p", "a")]).model_copy(
        update={"requirements": (*reqs[:-1], unlocated)}
    )
    placed = requirement_segments(marked, [(0, 0, 10_000)])
    assert unlocated.id not in placed and len(placed) == len(reqs) - 1
    verdicts = {item.id: "affirmed" for item in reqs[:-1]} | {unlocated.id: "negated"}
    arguments = {"mode": "required", "listed": {("p", "a")}, "requirement_segments": placed}
    denied = ledger_segment_decisions(
        marked,
        verdicts=verdicts,
        **arguments,  # type: ignore[arg-type]
    )
    assert denied[0].scope is not AuthorityScope.NON_REMOVAL
    # Placing every requirement restores the grant: the denial comes from the gap, nothing else.
    everyone = dict.fromkeys((item.id for item in reqs), 0)
    verdicts[unlocated.id] = "affirmed"
    granted = ledger_segment_decisions(
        marked,
        verdicts=verdicts,
        **{**arguments, "requirement_segments": everyone},  # type: ignore[arg-type]
    )
    assert granted[0].scope is AuthorityScope.NON_REMOVAL


def test_an_unplaced_item_does_not_hide_a_reader_contradiction_on_a_removal_segment() -> None:
    """P2: demote ``AFFIRMED`` only for an affirmative segment; a removal-only segment keeps it."""

    reqs = list(BASE_LEDGER.requirements)
    last = reqs[-1]
    unlocated = last.model_copy(
        update={"source": last.source.model_copy(update={"start": None, "end": None})}
    )
    ledger = BARE_LEDGER.model_copy(update={"requirements": (*reqs[:-1], unlocated)})
    placed = requirement_segments(ledger, [(0, 0, 10_000)])
    assert unlocated.id not in placed
    # The reader affirms every requirement of a segment the planner marked removal-only.
    verdicts = {item.id: "affirmed" for item in reqs}
    arguments = {"mode": "required", "listed": {("p", "a")}, "verdicts": verdicts}

    def scope(shape: str, placement: Mapping[str, int]) -> AuthorityScope:
        marked = carrying(ledger, shape, identities=[("p", "a")])
        decided = ledger_segment_decisions(
            marked,
            requirement_segments=placement,
            **arguments,  # type: ignore[arg-type]
        )
        return decided[0].scope

    everyone = dict.fromkeys((item.id for item in reqs), 0)
    assert scope("removal_only", everyone) is AuthorityScope.NONE  # contradiction, all placed
    assert scope("removal_only", placed) is AuthorityScope.NONE  # still, with a gap
    # A reader that negates, or no reader, leaves the removal grant as before.
    arguments["verdicts"] = {item.id: "negated" for item in reqs}
    assert scope("removal_only", placed) is AuthorityScope.REMOVAL_ONLY
    # The affirmative segment is still denied while a requirement is unplaced.
    arguments["verdicts"] = {item.id: "affirmed" for item in reqs}
    assert scope("affirmative", placed) is AuthorityScope.NONE
    assert scope("affirmative", everyone) is not AuthorityScope.NONE


def test_a_ledger_without_a_record_earns_nothing_and_off_grants_nothing() -> None:
    ledger = BARE_LEDGER
    assert (
        ledger_segment_decisions(
            ledger, mode="required", listed=[], requirement_segments={}, verdicts={}
        )
        == {}
    )
    marked = carrying(ledger, "affirmative", identities=[("p", "a")])
    off = ledger_segment_decisions(
        marked,
        mode="off",
        listed=[("p", "a")],
        requirement_segments={"r": 0},
        verdicts={"r": "affirmed"},
    )
    assert off[0].scope is AuthorityScope.NONE


def test_requirements_map_to_the_prompt_segment_that_holds_them() -> None:
    ledger = BASE_LEDGER
    envelope = invocation().original_prompt
    spans = [(item.index, item.start, item.end) for item in segment_prompt(envelope)]
    mapped = requirement_segments(ledger, spans)
    assert set(mapped.values()) == {0} and set(mapped) == {item.id for item in ledger.requirements}
    assert requirement_segments(ledger, [(0, 0, 1)]) == {}


# ---- second reader: the auto-reference stage (merged off) -------------------------------------


def settings_with(**fields: Any) -> RequirementPlannerSettings:
    raw = copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["requirement_planner"]
    )
    if fields.get("mode") == "required":
        fields = {**MIXED_SPAN_TEST_KEYS, **fields}
    raw["language_fields"].update(fields)
    # Standalone validation skips the role-binding compile that fills the planner backend.
    raw["planner_provider_id"] = "local"
    return RequirementPlannerSettings.model_validate(raw)


JUDGE = {
    "mode": "judge",
    "provider_id": "local",
    "role": "audit",
    "require_different_model": False,
    "timeout_seconds": 7.5,
    **READER_CAP_TEST_KEY,
}
NO_READER = {
    key: value
    for key, value in {**JUDGE, "mode": "off", "timeout_seconds": 5.0}.items()
    if key not in READER_CAP_TEST_KEY
}


def stage_decisions(planner: RequirementPlannerSettings, ledger: Any, run: Any) -> Any:
    stand_in = SimpleNamespace(_planner_settings=planner)  # labelled double for the stage
    return AutoReferenceStage._language_decisions(
        stand_in,  # type: ignore[arg-type]
        ledger,
        invocation().original_prompt,
        run,
    )


def test_the_stage_reads_the_judge_verdicts_it_already_asked_for() -> None:
    marked = carrying(BARE_LEDGER, "affirmative", identities=[("local", "m")])
    listed = [
        {
            "provider_id": "local",
            "model": "m",
            "report_path": "runs/r.json",
            "report_sha256": "0" * 64,
        }
    ]
    planner = settings_with(mode="required", reviewed_second_reader=JUDGE, authority=listed)
    ids = [item.id for item in marked.requirements]
    run = NegationRun(dict.fromkeys(ids, "affirmed"), None, 1, "m", ())
    decisions = stage_decisions(planner, marked, run)
    assert decisions[0].scope is AuthorityScope.NON_REMOVAL
    denied = NegationRun({**dict.fromkeys(ids, "affirmed"), ids[0]: "negated"}, None, 1, "m", ())
    assert stage_decisions(planner, marked, denied)[0].scope is AuthorityScope.NONE
    assert stage_decisions(planner, marked, None)[0].scope is AuthorityScope.NONE


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "required", "reviewed_second_reader": NO_READER},
        {"mode": "off", "reviewed_second_reader": NO_READER},
    ],
)
def test_the_stage_asks_nothing_of_a_profile_without_the_judge_reader(
    fields: dict[str, Any],
) -> None:
    marked = carrying(BARE_LEDGER, "affirmative", identities=[("p", "m")])
    assert stage_decisions(settings_with(**fields), marked, None) is None
    plain = settings_with(mode="required", reviewed_second_reader=JUDGE)
    assert stage_decisions(plain, BARE_LEDGER, None) is None


# ---- second reader: the reviewed fork -----------------------------------------------------------


class Judge:
    """Labelled double of the VLM judge: one scripted verdict per requirement."""

    def __init__(self, verdict: str = "affirmed", *, broken: bool = False) -> None:
        self.verdict = verdict
        self.broken = broken
        self.timeouts: list[float] = []

    def __call__(self, *, user_text: str, timeout_seconds: float, **_: Any) -> NegationJudgeReply:
        self.timeouts.append(timeout_seconds)
        payload = json.loads(user_text)
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "verdicts": [
                    {"keyword_id": item["keyword_id"], "verdict": self.verdict, "reason": "r"}
                    for item in payload["keywords"]
                ],
            }
        )
        digest = "0" * 64 if self.broken else hashlib.sha256(content.encode()).hexdigest()
        return NegationJudgeReply(content=content, sha256=digest, model="judge-model")


def fork_gate(planner: Any, judge: Any) -> None:
    require_reviewed_second_reader(
        planner,
        BASE_LEDGER,
        request_text=invocation().original_prompt.raw_content,
        parent_job_id="parent-1",
        second_reader=judge,
        request_allow_cloud=True,
    )


def test_the_fork_runs_one_bounded_judge_call_and_passes_on_full_affirmation() -> None:
    planner = settings_with(mode="required", reviewed_second_reader=JUDGE)
    judge = Judge()
    fork_gate(planner, judge)
    assert judge.timeouts == [7.5]
    assert run_reviewed_second_reader(
        judge,
        ledger=BASE_LEDGER,
        request_text=invocation().original_prompt.raw_content,
        timeout_seconds=3.0,
        owner_run_id="x",
    )
    assert judge.timeouts == [7.5, 3.0]


@pytest.mark.parametrize(
    ("judge", "code"),
    [
        (None, "reviewed_second_reader_unavailable"),
        (Judge("negated"), "reviewed_second_reader_not_affirmed"),
        (Judge("unknown"), "reviewed_second_reader_not_affirmed"),
        (Judge(broken=True), "reviewed_second_reader_not_affirmed"),
    ],
)
def test_the_fork_refuses_without_a_full_affirmation(judge: Any, code: str) -> None:
    with pytest.raises(OperatorReviewError, match=code):
        fork_gate(settings_with(mode="required", reviewed_second_reader=JUDGE), judge)


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "required", "reviewed_second_reader": NO_READER},
        {"mode": "off", "reviewed_second_reader": NO_READER},
    ],
)
def test_the_fork_asks_nothing_when_the_profile_names_no_judge_reader(
    fields: dict[str, Any],
) -> None:
    judge = Judge("negated")
    fork_gate(settings_with(**fields), judge)
    assert judge.timeouts == []


def test_the_fork_refuses_settings_that_are_not_the_planner_profile() -> None:
    with pytest.raises(OperatorReviewError, match="planner is unavailable"):
        fork_gate(object(), Judge())
