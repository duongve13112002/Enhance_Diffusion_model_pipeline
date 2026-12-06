"""A merged reply's plan is trusted only through the planner's authority (R3-MERGED-VLM M3a).

Pre-mortem attack class 1 of ``.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md``. The merged reply is
untrusted data: its ``plan`` becomes a ledger only through ``bind_merged_plan``
(``resolve_planner_payload``, ``ledger_from_planner_payload``, the consumers' trust test). Every
reply here comes from the labelled ``MergedVlmDouble``; nothing is live evidence of a model.
Invariant under test: an untrusted or absent plan never yields a trusted ledger, and a ledger that
was already trusted is never overwritten by model output.
"""

from __future__ import annotations

import asyncio
import json
import unicodedata
from collections.abc import Mapping
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_references import ConceptBinding, build_merged_evidence
from image_correction.merged_vlm_service import MERGED_VLM_UNAVAILABLE, PLAN_UNTRUSTED
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import bind_merged_plan
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.merged_vlm_service_doubles import (
    DESCRIPTOR,
    EDIT_PROMPT,
    FAST,
    GEN_PROMPT,
    TAG_PROMPT,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
    step_for,
    tags,
)

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
KHAN = RetrievedConcept("khan_dong", "Khan dong", "A turban-like headdress.")
GOLD = {"cat_c": "wanted"}
NEGATION_PROMPT = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"
LONG_PROMPT = "a red cat sitting on a blue sofa near a green window with white curtains"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _plan(*requirements: tuple[int, str], non_visual: tuple[tuple[int, str], ...] = ()) -> dict:
    return {
        "coverage_complete": True,
        "requirements": [
            {"atomic": True, "segment": segment, "excerpt": excerpt, "kind": "entity"}
            for segment, excerpt in requirements
        ],
        "non_visual": [{"segment": s, "excerpt": e} for s, e in non_visual],
        "source_selectors": [],
    }


def _serve(text: str, plan: Mapping[str, Any] | None, *, concepts: list[Any] | None = None) -> Any:
    transport = TransportDouble(default=oracle(GOLD, plan=plan))
    service = service_for(transport, planning=fast_planning(), **FAST)
    step = step_for(text, concepts=concepts if concepts is not None else [CAT])
    return _run(service.run(step))


def _assert_failed_closed(outcome: Any) -> None:
    assert outcome.failure == PLAN_UNTRUSTED
    assert outcome.plan_requested and not outcome.ledger_trusted
    assert outcome.ledger.status is not LedgerStatus.COMPLETE
    assert outcome.reply is None and outcome.prompt is None
    assert any(item.code == MERGED_VLM_UNAVAILABLE for item in outcome.ledger.diagnostics)
    # The received text is kept as digest-bound evidence, never interpreted.
    assert len(outcome.call.replies) == 1


# ----------------------------------------------------------------------------- the three plans


def test_untrusted_merged_plan_never_yields_trusted_ledger() -> None:
    bad = _plan((0, "a purple elephant"))

    outcome = _serve(GEN_PROMPT, bad)

    _assert_failed_closed(outcome)
    assert [item.outcome for item in outcome.attempts] != [PlannerAttemptOutcome.SUCCEEDED]


def test_plan_with_invalid_segment_fails_closed_with_plan_untrusted() -> None:
    outcome = _serve(GEN_PROMPT, _plan((99, "red cat")))

    _assert_failed_closed(outcome)
    attempt = outcome.attempts[-1]
    assert attempt.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert attempt.unmatched_excerpt_count >= 1


def test_plan_with_phantom_excerpt_fails_closed_with_plan_untrusted() -> None:
    outcome = _serve(EDIT_PROMPT, _plan((0, "tô bún bò huế")))

    _assert_failed_closed(outcome)
    assert outcome.attempts[-1].unmatched_excerpt_count >= 1
    # The hallucinated requirement is in no ledger the caller can read.
    assert all("bún bò" not in item.source.excerpt for item in outcome.ledger.requirements)


def test_model_declared_incomplete_coverage_fails_closed() -> None:
    plan = _plan((0, "red cat"))
    plan["coverage_complete"] = False
    outcome = _serve(LONG_PROMPT, plan)

    _assert_failed_closed(outcome)
    assert outcome.ledger.model_coverage_complete is not True


def test_the_same_prompt_with_a_covering_plan_is_trusted() -> None:
    # Control: the failures above are the plan's, not the prompt's or the harness's.
    full = _plan(
        (0, "a red cat"),
        (0, "sitting on"),
        (0, "a blue sofa"),
        (0, "near a green window"),
        (0, "with white curtains"),
    )

    outcome = _serve(LONG_PROMPT, full)

    assert outcome.failure is None and outcome.ledger_trusted
    assert outcome.ledger.status is LedgerStatus.COMPLETE
    assert outcome.ledger.coverage_verdict.value == "trusted"
    assert [item.outcome for item in outcome.attempts] == [PlannerAttemptOutcome.SUCCEEDED]


# ----------------------------------------------------------------------------- the reply shape


@pytest.mark.parametrize(
    ("plan_key", "code"), [("missing", "plan_missing"), ("null", "plan_invalid")]
)
def test_plan_required_missing_plan_key_fails_closed_with_the_plan_code(
    plan_key: str, code: str
) -> None:
    def reply(rendered: Any) -> str:
        payload = json.loads(oracle(GOLD)(rendered))
        if plan_key == "missing":
            payload.pop("plan", None)
        else:
            payload["plan"] = None
        return json.dumps(payload)

    transport = TransportDouble(default=reply)
    outcome = _run(
        service_for(transport, planning=fast_planning(), **FAST).run(step_for(GEN_PROMPT))
    )

    assert outcome.failure == code
    assert outcome.plan_requested and not outcome.ledger_trusted and outcome.reply is None


def test_a_plan_the_planner_model_refuses_keeps_its_fixed_schema_codes_as_evidence() -> None:
    # Decision 547: the merged reply's plan_invalid is a schema failure whose code is evidence.
    bound = {
        "coverage_complete": True,
        "requirements": [
            {"atomic": True, "segment": 0, "excerpt": "red cat", "kind": "entity"},
            {"atomic": True, "segment": 0, "excerpt": "a", "kind": "identity"},
            {
                "atomic": True,
                "segment": 0,
                "excerpt": "sitting",
                "kind": "event",
                "depends_on": [1],
            },
        ],
        "non_visual": [],
        "source_selectors": [],
    }
    transport = TransportDouble(default=oracle(GOLD, plan=bound))
    outcome = _run(
        service_for(transport, planning=fast_planning(), **FAST).run(
            step_for(GEN_PROMPT, concepts=[CAT])
        )
    )
    assert outcome.failure == "plan_invalid"
    attempt = outcome.attempts[-1]
    assert attempt.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    assert attempt.schema_error_category == "payload_validation"
    assert attempt.schema_error_codes == ("binding_target_kind",)
    assert attempt.schema_error_locations


def test_structured_prompt_requires_the_model_plan_and_cannot_shortcut_authority() -> None:
    standing = build_structured_requirement_ledger(tags(), None)
    assert standing.status is not LedgerStatus.COMPLETE
    transport = TransportDouble(default=MergedVlmDouble.malformed(GOLD, "plan_missing"))
    service = service_for(transport, planning=fast_planning(), **FAST)

    refused = _run(service.run(step_for(TAG_PROMPT, original=tags())))
    accepted = _run(
        service_for(TransportDouble(default=oracle(GOLD)), planning=fast_planning(), **FAST).run(
            step_for(TAG_PROMPT, original=tags())
        )
    )

    assert refused.failure == "plan_missing" and refused.reply is None
    assert refused.plan_requested and not refused.ledger_trusted
    assert accepted.failure is None and accepted.ledger_trusted
    assert accepted.plan_requested


# ----------------------------------------------------------------------------- stale plan


def test_a_plan_untrusted_first_attempt_does_not_bleed_into_a_trusted_retry() -> None:
    steps = [oracle(GOLD, plan=_plan((0, "a purple elephant"))), oracle(GOLD)]
    transport = TransportDouble(steps=steps)
    service = service_for(transport, planning=fast_planning(), local_attempts=2, **FAST)

    outcome = _run(service.run(step_for(GEN_PROMPT)))

    assert outcome.failure is None and outcome.ledger_trusted and outcome.call.calls == 2
    assert [item.outcome for item in outcome.attempts][-1] is PlannerAttemptOutcome.SUCCEEDED
    assert all("elephant" not in item.source.excerpt for item in outcome.ledger.requirements)
    assert transport.attempts == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REEVALUATION]
    assert len(outcome.call.replies) == 2


def test_a_plan_untrusted_attempt_then_a_defect_leaves_the_review_ledger() -> None:
    transport = TransportDouble(
        steps=[oracle(GOLD, plan=_plan((0, "a purple elephant"))), RuntimeError("closed")]
    )
    service = service_for(transport, planning=fast_planning(), local_attempts=2, **FAST)

    outcome = _run(service.run(step_for(GEN_PROMPT)))

    assert outcome.failure == "provider_failure" and not outcome.ledger_trusted
    assert outcome.ledger.status is not LedgerStatus.COMPLETE
    assert all("elephant" not in item.source.excerpt for item in outcome.ledger.requirements)


# ----------------------------------------------------------------------------- contradiction


def test_plan_verdict_contradiction_drops_reference_and_enforces_negative_scope() -> None:
    plan = _plan(
        (0, "Cho bé"),
        (0, "mặc áo ngũ thân"),
        (0, "nhưng không đội"),
        (0, "khăn đóng"),
    )
    gold = {"khan_dong": "excluded"}
    transport = TransportDouble(default=oracle(gold, plan=plan))
    service = service_for(transport, planning=fast_planning(), **FAST)

    outcome = _run(
        service.run(step_for(NEGATION_PROMPT, original=natural(NEGATION_PROMPT), concepts=[KHAN]))
    )

    assert outcome.failure is None
    evidence = build_merged_evidence(
        outcome.call,
        rule_net={},
        binding=ConceptBinding({"khan_dong": ("req-khan",)}),
        ledger_sha256=outcome.ledger.sha256,
    )
    (row,) = evidence.rows
    # The plan lists the turban words as an entity, the verdict excludes them: no reference.
    assert row.keep is False and row.drop_code is not None
    assert row.drop_code != MERGED_VLM_UNAVAILABLE


# ----------------------------------------------------------------------------- property 1

PROMPTS = st.sampled_from([GEN_PROMPT, LONG_PROMPT, EDIT_PROMPT, "no cat, a dog", "ひとつの赤い猫"])
WORDS = st.sampled_from(["cat", "red", "dog", "sofa", "tô", "phở", "猫", "purple elephant", "x"])


@st.composite
def plans(draw: st.DrawFn) -> tuple[str, dict[str, Any]]:
    text = draw(PROMPTS)
    pieces = [word for word in text.split() if word] or [text]
    excerpt = st.one_of(st.sampled_from(pieces), WORDS, st.text(min_size=1, max_size=12))
    requirement = st.tuples(st.integers(-2, 4), excerpt)
    items = draw(st.lists(requirement, min_size=0, max_size=6))
    hidden = draw(st.lists(st.tuples(st.integers(-1, 3), excerpt), max_size=3))
    return text, {
        "coverage_complete": True,
        "requirements": [
            {"atomic": True, "segment": s, "excerpt": e, "kind": "entity"} for s, e in items
        ],
        "non_visual": [{"segment": s, "excerpt": e} for s, e in hidden],
    }


@settings(max_examples=120, deadline=None)
@given(case=plans())
def test_plan_authority_is_strictly_gated_by_the_trusted_predicate(
    case: tuple[str, dict[str, Any]],
) -> None:
    text, raw = case
    try:
        payload = RequirementPlannerPayload.model_validate({"contract_version": "3", **raw})
    except ValueError:
        return  # the contract parser already refused it; nothing can be bound
    original = natural(text)

    binding = bind_merged_plan(
        edit_instruction=False,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        descriptor=DESCRIPTOR,
        attempt=PlannerAttemptKind.NORMAL,
        response_sha256="0" * 64,
        previous_attempts=(),
        order_check=None,
    )

    # Independent oracle: a plan with no excerpt that occurs in the prompt anchors nothing.
    anchored = any(
        unicodedata.normalize("NFC", entry["excerpt"]) in unicodedata.normalize("NFC", text)
        for entry in raw["requirements"]
    )
    if not anchored:
        assert not binding.trusted
    if not binding.trusted:
        return
    ledger = binding.ledger
    assert ledger is not None
    assert ledger.status is LedgerStatus.COMPLETE and ledger.coverage_verdict.value == "trusted"
    assert binding.attempt.outcome is PlannerAttemptOutcome.SUCCEEDED
    # Everything a trusted ledger holds is a real span of the user's prompt, never model text.
    for item in ledger.requirements:
        assert item.source.excerpt in original.raw_content
