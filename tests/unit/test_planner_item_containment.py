"""One planner item that fails to bind costs its own evidence, never that of its neighbours.

Fail-closed invariant under test: the ledger of such a reply stays empty and untrusted; its bound
ENTITY items are only candidate mentions for the untrusted retrieval route, which the judge must
still affirm. An item that failed, or that depends on one that failed, names nothing.

The planner service, the binder, the ledger and the stage code are real. Every provider, judge,
knowledge service and editor is a labelled CPU double; nothing here is live inference.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import json
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import pytest
from generation_leg_rig import LegRig
from hypothesis import given
from hypothesis import strategies as st
from path_b_rig import PROMPT as EDIT_PROMPT

from image_correction import planning_dispatch as pd
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.generation_untrusted_keywords import (
    _refused_items,
    build_untrusted_plan,
    contained_entity_spans,
    planner_entity_quotes,
)
from image_correction.merged_vlm_generation import MergedGenerationStep
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    MAX_LEDGER_REQUIREMENTS,
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptDetail,
    PlannerAttemptOutcome,
    PlannerDetailIssue,
    PlannerDetailItem,
    PlannerIssueCode,
)
from image_correction.requirement_planner import (
    REPAIR_UNTRUSTED_CODE,
    RequirementPlanningInvocation,
)
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.store_transfer import fixture_store_policy
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TARGET,
    TransportDouble,
    fast_planning,
    service_for,
)
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_generation_batch_e1_pipeline import INPUT, image
from tests.unit.test_generation_input_edit_intent import planning_source
from tests.unit.test_generation_pipeline_failures import finished
from tests.unit.test_generation_pipeline_runtime import context
from tests.unit.test_generation_planner import envelope
from tests.unit.test_generation_retrieval import (
    UNTRUSTED_LEDGER,
    Service,
    _client,
    retrieval_settings,
)
from tests.unit.test_generation_untrusted_keywords import judge_replying, settings_with
from tests.unit.test_planner_model_reading import planner, rig, service_plan
from tests.unit.test_planner_v16_binding import (
    command,
    preserve,
    replay_cases,
    reply,
    row,
    selector,
)
from tests.unit.test_planning_dispatch_stops_1066 import (
    LEG,
    REFERENCES,
    UNUSABLE,
    UNUSABLE_ON,
    submitted,
    x03,
)

Outcome = PlannerAttemptOutcome


def thing(excerpt: str, **fields: Any) -> dict[str, Any]:
    return row(excerpt, "entity", **{"change_kind": "object_add", **fields})


def link(excerpt: str, *targets: int, kind: str = "relation", change: str = "layout") -> Any:
    return row(excerpt, kind, change_kind=change, depends_on=list(targets), negative_target="none")


# The recorded reply of job G09: 14 items, of which only the last ("en") did not bind.
G09 = (
    "Una mujer mayor con áo tứ thân y sombrero nón quai thao, sentada junto a una tinaja de agua "
    "en un patio de ladrillo."
)


def g09_rows() -> tuple[dict[str, Any], ...]:
    return (
        thing("Una mujer mayor"),
        link("mayor", 0, kind="attribute", change="age_or_gender"),
        thing("áo tứ thân"),
        thing("sombrero nón quai thao"),
        link("sombrero nón quai thao", 3, kind="identity", change="identity"),
        link("áo tứ thân", 2, kind="identity", change="identity"),
        link("con", 0, 2, change="attribute"),
        link("sentada", 0, kind="event", change="pose"),
        thing("una tinaja de agua"),
        link("de agua", 8, kind="attribute", change="attribute"),
        link("junto a", 0, 8),
        thing("un patio de ladrillo"),
        link("de ladrillo", 11, kind="attribute", change="attribute"),
        link("en", 0, 11),
    )


# The recorded reply of job R01: an edit whose selector names its target through the wrong row.
R01 = "Đổi bát mì trên bàn thành phở bò như ảnh mẫu. Giữ nguyên bàn và các vật xung quanh."


def r01_reply() -> dict[str, Any]:
    kept = preserve("Giữ nguyên bàn", 1)
    kept["segment"] = 1
    named = selector("trên bàn", 3, 0, 1)
    del named["left_context"], named["right_context"]
    return legacy(
        thing("bát mì", change_kind="object_replace"),
        thing("bàn", change_kind="attribute"),
        thing("phở bò"),
        command("Đổi bát mì trên bàn thành phở bò", "object_replace", [0, 2], []),
        link("trên bàn", 0, 1),
        kept,
        source_selectors=[named],
    )


async def planned(
    prompt: str,
    body: dict[str, Any],
    *,
    edit: bool = False,
    mode: str = "on",
    retrieval: str | None = None,
    wire: str = "v16",
    repair: int = 0,
) -> Any:
    """One job planned by the real stage from one scripted reply."""

    service, _ = planner([json.dumps(body, ensure_ascii=False)], wire=wire, repair=repair)
    built = rig(service, mode=mode)
    if retrieval is not None:
        chosen = built._settings.retrieval.model_copy(update={"mode": retrieval})
        built._settings = built._settings.model_copy(update={"retrieval": chosen})
    return await built.plan(edit_context(prompt) if edit else context(prompt))


def edit_context(prompt: str) -> Any:
    job = context(prompt)
    return replace(
        job,
        submission=replace(job.submission, input_image=image(INPUT)),
        planning_source=planning_source(),
        unusable_reply_dispatch=True,
    )


def codes(ledger: Any) -> set[str]:
    return {
        issue.code
        for attempt in ledger.planner_attempts
        if attempt.detail is not None
        for issue in attempt.detail.issues
    }


def mentions(outcome: Any) -> set[str]:
    return {item.query for item in outcome.keyword_set.keywords}


def assert_no_plan(ledger: Any) -> None:
    """The refused reply left no requirement and no trust behind, whatever is kept beside it."""

    assert ledger.requirements == ()
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert ledger.status is not LedgerStatus.COMPLETE


# --- job G09 ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", ["v15", "v16"])
async def test_g09_keeps_its_thirteen_bound_items_when_the_last_is_ambiguous(wire: str) -> None:
    """ "en" also stands inside "sentada": that relation fails, the five things survive."""

    expected = tuple(g09_rows()[index]["excerpt"] for index in (0, 2, 3, 8, 11))
    outcome = await planned(G09, (legacy if wire == "v15" else reply)(*g09_rows()), wire=wire)
    (attempt,) = outcome.ledger.planner_attempts
    assert attempt.outcome is Outcome.INCOMPLETE_COVERAGE
    assert {issue.item for issue in attempt.detail.issues} == {13}
    assert "binding_ambiguous" in codes(outcome.ledger)
    assert sum(item.start is not None for item in attempt.detail.items) == 13
    assert_no_plan(outcome.ledger)
    original = original_prompt_envelope("j", G09)
    assert planner_entity_quotes(outcome.ledger, contained_in=original) == expected
    assert outcome.untrusted.refusal is None
    # The profile's own limit of four keywords applies, visibly, as to any other plan.
    assert mentions(outcome) <= {item.casefold() for item in expected}
    assert len(outcome.keyword_set.requested) == 4
    assert outcome.untrusted.exposed == {item.keyword_id for item in outcome.keyword_set.keywords}


@pytest.mark.asyncio
async def test_a_word_that_stands_twice_stays_ambiguous_and_contained() -> None:
    prompt = "a red cat on a mat, a blue bird on a branch"
    rows = (thing("a red cat"), thing("a mat"), thing("a blue bird"), link("on", 0, 1))
    outcome = await planned(prompt, reply(*rows))
    assert "binding_ambiguous" in codes(outcome.ledger)
    assert_no_plan(outcome.ledger)
    assert mentions(outcome) == {"a red cat", "a mat", "a blue bird"}


# --- every other refusal that empties the ledger ------------------------------------------

SCENE = "a red cat beside a blue bird under a green tree."


def things() -> tuple[dict[str, Any], ...]:
    return thing("a red cat"), thing("a blue bird"), thing("a green tree")


def unbound() -> tuple[dict[str, Any], ...]:
    """A quote that is not in the prompt, and the relation that depends on it."""

    return *things()[:2], thing("a grey tree"), link("under", 1, 2)


def read_twice() -> tuple[dict[str, Any], ...]:
    """Two readings of the tree: neither names it."""

    return *things(), thing("a green tree", role="retained", change_kind="attribute")


def unplaced_negative() -> tuple[dict[str, Any], ...]:
    """The refused negative names the bird, so whether the user wants it is unresolved."""

    removal = {"change_kind": "object_remove", "depends_on": [1], "negative_target": 1}
    return *things(), row("under", "negative", "negative", **removal)


def unplaced_negative_of_a_repeat() -> tuple[dict[str, Any], ...]:
    """The refused negative names a second, equal row of the bird: the first names it no more."""

    removal = {"change_kind": "object_remove", "depends_on": [3], "negative_target": 3}
    repeat = thing("a blue bird")
    return *things(), repeat, row("under", "negative", "negative", **removal)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "rows", "expected"),
    [
        ("binding_unbound", unbound, {"a red cat", "a blue bird"}),
        ("binding_duplicate_conflict", read_twice, {"a red cat", "a blue bird"}),
        ("binding_negative_target_span", unplaced_negative, {"a red cat", "a green tree"}),
        (
            "binding_negative_target_span",
            unplaced_negative_of_a_repeat,
            {"a red cat", "a green tree"},
        ),
    ],
)
async def test_each_refusal_costs_only_its_own_things(
    code: str, rows: Callable[[], tuple[dict[str, Any], ...]], expected: set[str]
) -> None:
    outcome = await planned(SCENE, reply(*rows()))
    assert code in codes(outcome.ledger)
    assert_no_plan(outcome.ledger)
    assert mentions(outcome) == expected


@pytest.mark.asyncio
async def test_unbound_non_visual_text_costs_no_thing() -> None:
    aside = {"segment": 0, "excerpt": "please", "left_context": "", "right_context": ""}
    outcome = await planned(SCENE, reply(*things(), non_visual=[aside]))
    assert "binding_unbound" in codes(outcome.ledger)
    assert_no_plan(outcome.ledger)
    assert mentions(outcome) == {"a red cat", "a blue bird", "a green tree"}


@pytest.mark.asyncio
async def test_a_denied_thing_among_the_survivors_still_waits_for_the_judge() -> None:
    prompt = "a bowl of pho on a table on a mat, no scallions"
    denied = row(
        "no scallions",
        "negative",
        "negative",
        change_kind="object_remove",
        depends_on=[2],
        negative_target=2,
    )
    rows = (thing("a bowl of pho"), thing("a table"), thing("scallions"), link("on", 0, 1), denied)
    service, _ = planner([json.dumps(reply(*rows))], wire="v16")
    built = rig(service)
    outcome = await built.plan(context(prompt))
    assert "binding_ambiguous" in codes(outcome.ledger)
    exposed = {item.keyword_id for item in outcome.keyword_set.keywords}
    assert outcome.untrusted.exposed == exposed and len(exposed) == 3
    built._reference_verifier = judge_replying(
        lambda text: "negated" if "scallions" in text else "affirmed"
    )
    judged, _record = built._judge_untrusted(context(prompt), outcome.untrusted)
    assert {item.query for item in judged.requested} == {"a bowl of pho", "a table"}


@pytest.mark.asyncio
async def test_a_bound_thing_named_twice_is_set_aside_on_record() -> None:
    """The bird is placed by its context, but its bare text cannot be placed again."""

    prompt = "bird on a branch on a mat, a red cat and one more bird"
    first = thing("bird", right_context=" on a branch")
    outcome = await planned(prompt, reply(first, thing("a red cat"), link("on", 0, 1)))
    assert_no_plan(outcome.ledger)
    assert mentions(outcome) == {"a red cat"}
    assert [(item.ledger_requirement_id, item.reason) for item in outcome.keyword_set.excluded] == [
        ("quote-1", "query_binding_unsupported")
    ]
    # Alone it has no neighbour to protect, so the whole plan is refused as before.
    alone = await planned(prompt, reply(first, link("on", 0)))
    assert alone.untrusted.refusal == "model_quote_unbound"


@pytest.mark.asyncio
async def test_a_thing_that_also_stands_inside_a_longer_word() -> None:
    """The bare quote is ambiguous by itself; placed by its context, it is set aside on record."""

    prompt = "a cat on a mat beside a catalog on a table"
    mat, on = thing("a mat"), link("on", 0, 1)
    bare = await planned(prompt, reply(thing("cat"), mat, on))
    assert {issue.item for issue in bare.ledger.planner_attempts[0].detail.issues} == {0, 2}
    placed = await planned(prompt, reply(thing("cat", right_context=" on a mat"), mat, on))
    assert {issue.item for issue in placed.ledger.planner_attempts[0].detail.issues} == {2}
    assert mentions(bare) == mentions(placed) == {"a mat"}
    assert [item.reason for item in placed.keyword_set.excluded] == ["query_binding_unsupported"]


# --- the switches -------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("switches", [{"mode": "off"}, {"retrieval": "off"}], ids=str)
async def test_a_profile_that_is_off_keeps_nothing(switches: dict[str, str]) -> None:
    outcome = await planned(SCENE, reply(*unbound()), **switches)
    assert_no_plan(outcome.ledger)
    assert outcome.untrusted is None and outcome.keyword_set is None
    assert outcome.keyword_judge_record is None


# --- edits --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unusable_edit_reply_searches_nothing() -> None:
    """Job R01 (decision 1077). As a generation the same reply still names its dish."""

    outcome = await planned(R01, r01_reply(), edit=True, wire="v15", repair=1)
    assert outcome.ledger.planner_attempts[0].repair_skip_reason is not None
    assert "binding_selector_target_conflict" in codes(outcome.ledger)
    assert outcome.planner_stop == pd.PLANNER_STOP_UNUSABLE_REPLY
    assert_no_plan(outcome.ledger)
    assert outcome.untrusted is None and outcome.keyword_set is None
    # The refused selector's target ("bát mì") names nothing; "bàn" stands twice in the prompt.
    spans = contained_entity_spans(outcome.ledger, original_prompt_envelope("j", R01))
    assert [R01[start:end] for start, end in spans] == ["bàn", "phở bò"]


@pytest.mark.asyncio
async def test_an_edit_reply_emptied_by_one_item_searches_nothing() -> None:
    """The reply built the edit's own ledger: with its rows it reads as ever, emptied it names
    nothing."""

    body = legacy(*things(), coverage_complete=False)
    whole = await planned(SCENE, body, edit=True, wire="v15")
    body["requirements"].append(legacy(link("a", 0, 1))["requirements"][0])
    refused = await planned(SCENE, body, edit=True, wire="v15")
    assert len(whole.ledger.requirements) == 3
    assert mentions(whole) == {"a red cat", "a blue bird", "a green tree"}
    assert "binding_ambiguous" in codes(refused.ledger)
    assert_no_plan(refused.ledger)
    assert refused.untrusted.refusal == "no_mentions" and mentions(refused) == set()
    for outcome in (whole, refused):
        assert outcome.ledger.edit_job == "edit-v1" and outcome.planner_stop is None


@pytest.mark.asyncio
async def test_an_edit_the_planner_refused_as_an_operation_keeps_nothing() -> None:
    """The same thing declared as replaced and as added is a refused operation, not a mention."""

    rows = (
        thing("bát mì", change_kind="object_replace"),
        thing("bát mì"),
        thing("phở bò"),
    )
    service, _ = planner([json.dumps(reply(*rows), ensure_ascii=False)], wire="v16")
    result = await service.plan(
        RequirementPlanningInvocation(
            request_id="reading-1",
            allow_cloud=True,
            original_prompt=envelope(R01),
            enhanced_prompt=None,
            source_image=None,
            edit_instruction=True,
        )
    )
    assert "operation_endpoint_conflict" in codes(result.ledger)
    assert contained_entity_spans(result.ledger, original_prompt_envelope("j", R01)) == ()


# --- the merged planner -------------------------------------------------------------------


def merged_plan(*rows: dict[str, Any]) -> dict[str, Any]:
    """The plan member of a merged reply, whose rows carry no context or role."""

    kept = {"segment", "excerpt", "kind", "atomic", "depends_on", "negative_target"}
    return {
        "coverage_complete": True,
        "requirements": [{key: item[key] for key in kept & item.keys()} for item in rows],
        "non_visual": [],
        "source_selectors": [],
    }


def merged_step(*steps: Any) -> MergedGenerationStep:
    transport = TransportDouble(steps=steps)
    limits: dict[str, Any] = {**FAST, "local_attempts": len(steps)}
    return MergedGenerationStep(
        service=service_for(transport, planning=fast_planning(), **limits),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", [False, True], ids=["generation", "edit"])
@pytest.mark.parametrize("cut_off", [False, True], ids=["reply", "then-deadline"])
async def test_the_merged_planner_contains_a_refused_item_too(edit: bool, cut_off: bool) -> None:
    plan = merged_plan(*things(), link("a", 0, 1))
    steps: tuple[Any, ...] = (MergedVlmDouble(gold={}, plan=plan),)
    built = rig(object_planner())
    built._merged = merged_step(*steps, *(("stuck",) if cut_off else ()))
    built._merged_edit_target = TARGET
    outcome = await built.plan(edit_context(SCENE) if edit else context(SCENE))
    assert "binding_ambiguous" in codes(outcome.ledger)
    assert outcome.merged.call.reply is None
    assert_no_plan(outcome.ledger)
    if cut_off:
        assert outcome.untrusted.refusal == "model_reading_missing" and mentions(outcome) == set()
    elif edit:
        assert outcome.planner_stop is not None and outcome.untrusted is None
    else:
        assert mentions(outcome) == {"a red cat", "a blue bird", "a green tree"}


def object_planner() -> Any:
    """The standalone planner of a merged profile; it must not be asked."""

    service, _ = planner([])
    return service


# --- the whole job ------------------------------------------------------------------------


def legacy(*rows: dict[str, Any], **fields: Any) -> dict[str, Any]:
    """The same rows on wire v15, which jobs G09 and R01 and the edit leg's planner double use."""

    dropped = {"role", "left_context", "right_context"}
    plan = merged_plan()
    plan["requirements"] = [{key: item[key] for key in item.keys() - dropped} for item in rows]
    return {"contract_version": "5", **plan, **fields}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False], ids=["retrieval-on", "retrieval-off"])
@pytest.mark.parametrize("stopped", [True, False], ids=["unusable-reply", "emptied-ledger"])
async def test_the_edit_sent_without_a_plan_is_the_same_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, on: bool, stopped: bool
) -> None:
    """An edit without a plan searches and asks nothing, whatever the profile (decision 1077)."""

    leg = LegRig(project_tmp, monkeypatch, keys=(*LEG, UNUSABLE))
    if stopped:
        # The refusal of job R01: a selector on a command row, for which the repair is skipped.
        # It also names a row the reply does not have.
        named = selector("sang đỏ", 2, 40, 1)
        del named["left_context"], named["right_context"]
        body = legacy(
            thing("màu", change_kind="object_replace"),
            thing("áo"),
            command("Đổi màu áo", "object_replace", [0, 1], []),
            source_selectors=[named],
        )
    else:
        body = legacy(thing("áo"), link("absent", 0))
    script = (json.dumps(body, ensure_ascii=False),) * (2 if stopped else 1)
    service, generator, _planner = x03(project_tmp, leg, UNUSABLE_ON, script=script)
    knowledge = Service({"segment-1": [Ref("ao-1", raw=0.9)]})
    built = service._stages
    asked: list[dict[str, Any]] = []
    if on:
        chosen = settings_with()
        for owner in (built, service):
            owner._settings = owner._settings.model_copy(update={"retrieval": chosen})
        built._retrieval_client_factory = lambda: _client(knowledge)
        built._transfer_reader_policy = fixture_store_policy()
        built._reference_verifier = judge_replying("affirmed", calls=asked)
    handed: list[Any] = []
    correct = leg.corrector.correct

    async def recorded(handoff: Any) -> Any:
        handed.append(handoff)
        return await correct(handoff)

    monkeypatch.setattr(leg.corrector, "correct", recorded)
    try:
        job = await submitted(service)
        ((request, _instruction),) = leg.editor.calls
        (handoff,) = handed
        assert handoff.bundle is None and handoff.service_bundle_bytes is None
        assert handoff.reference_blobs == {} and handoff.frozen_bundle_withheld is None
        assert [item.change_instruction for item in request.edits] == [EDIT_PROMPT]
        sent = [item.image.data for item in request.references]
        assert sent == [item.data for item in REFERENCES]
        assert generator.calls == []
        assert ("planner_stop" in job.record) is stopped
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
        assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
        assert "ledger_untrusted" in job.record["caps"]
        assert knowledge.requests == [] and asked == []
        if on and not stopped:
            # As before the containment: the emptied edit ledger names nothing to search.
            assert job.record["retrieval"]["cause"] == "no_mentions"
        else:
            assert job.record["retrieval"] == {"status": "skipped", "reason": "ledger_untrusted"}
    finally:
        await service.aclose()
        await leg.close()


class RealPlanStages(ScriptedStages):
    """The scripted stages of the pipeline rig around the real plan and judge of ``built``."""

    built: Any = None
    selected: tuple[str, ...] = ()

    async def plan(self, context: Any) -> Any:
        self._log("plan", context)
        return await self.built.plan(context)

    def judge_untrusted(self, context: Any, plan: Any) -> Any:
        self._log("judge_untrusted", context)
        return self.built.judge_untrusted(context, plan)

    async def select_concepts(self, context: Any, plan: Any) -> Any:
        self.selected = tuple(item.query for item in plan.keyword_set.requested)
        return await super().select_concepts(context, plan)


async def generated(
    root: Path,
    *,
    judge: Any,
    admission: Any = None,
    mode: str = "on",
    planning: int = 60,
    selection: bool = True,
) -> tuple[Any, RealPlanStages, Service]:
    """One whole generation job whose planner reply is ``unbound()``."""

    chosen = retrieval_settings(
        max_keywords=4,
        # The block has its own keyword limit, 1 in the shared fixture; both survivors must fit.
        untrusted_ledger={**UNTRUSTED_LEDGER, "mode": mode, "max_keywords": 4},
        concept_selection=selection_settings() if selection else None,
    )
    base = pipeline_settings(retrieval=chosen)
    deadlines = base.deadlines.model_copy(update={"planning_seconds": planning})
    settings = base.model_copy(update={"deadlines": deadlines})
    knowledge = Service({"segment-1": [Ref("cat-1", raw=0.9)]})
    stages = RealPlanStages(settings, retrieval_client_factory=lambda: _client(knowledge))
    stages.negation_judge = judge_replying("affirmed")
    stages.built = rig(planner([json.dumps(reply(*unbound()))], wire="v16")[0])
    stages.built._settings = settings
    stages.built._reference_verifier = judge
    stages.built._reference_admission = admission
    service, _, _ = make_service(root, stages, settings=settings, clock=lambda: NOW)
    try:
        return await finished(service, prompt=SCENE, n=1), stages, knowledge
    finally:
        await service.aclose()


def outcome_of(job: Any, stages: RealPlanStages) -> dict[str, Any]:
    """What the user and the record see of the job's end, without its measured times."""

    return {
        "state": job.state,
        "failure": job.record.get("failure"),
        "caps": job.record["caps"],
        "retrieval": job.record["retrieval"],
        "generated": [(prompt, sent) for _call, prompt, sent in stages.calls["generate_args"]],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", [True, False], ids=["selection", "no-selection"])
async def test_a_judged_survivor_reaches_selection_and_retrieval(
    tmp_path: Path, selection: bool
) -> None:
    calls: list[dict[str, Any]] = []
    job, stages, knowledge = await generated(
        tmp_path, judge=judge_replying("affirmed", calls=calls), selection=selection
    )
    survivors = ("a red cat", "a blue bird")
    names = [item["stage"] for item in job.record["timeline"]]
    if selection:
        (call,) = calls
        assert 0 < call["timeout_seconds"] <= UNTRUSTED_LEDGER["negation_judge"]["timeout_seconds"]
        assert stages.selected == survivors
        assert names[:4] == ["planning", "keyword_judge", "concept_selection", "retrieval"]
    else:
        # Without selection the judge stays inside the retrieval stage (here the rig's double).
        assert "keyword_judge" not in names and "judge_untrusted" not in stages.names()
        body = json.loads(knowledge.requests[0].content)
        assert tuple(item["query"] for item in body["keywords"]) == survivors
        assert job.record["retrieval"]["references"] == 1
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert "ledger_untrusted" in job.record["caps"]


@pytest.mark.asyncio
@pytest.mark.parametrize("defect", ["slow", "broken"])
async def test_a_judge_that_gives_no_answer_in_time_costs_the_mentions_not_the_job(
    tmp_path: Path, defect: str
) -> None:
    """The slow double ignores its own timeout, as a client that only bounds each read may."""

    ready = judge_replying("affirmed")

    def slow(**kwargs: Any) -> Any:
        assert kwargs["timeout_seconds"] <= 2
        time.sleep(3)
        return ready(**kwargs)

    def broken(**_: Any) -> str | None:
        raise RuntimeError("labelled admission defect")

    fault = {"judge": slow} if defect == "slow" else {"judge": ready, "admission": broken}
    job, stages, knowledge = await generated(tmp_path / "on", planning=2, **fault)
    off_job, off_stages, _ = await generated(tmp_path / "off", judge=ready, mode="off")
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert outcome_of(job, stages) == outcome_of(off_job, off_stages)
    assert job.record["retrieval"] == {"status": "skipped", "reason": "ledger_untrusted"}
    assert knowledge.requests == [] and "select_concepts" not in stages.names()
    (entry,) = [item for item in job.record["timeline"] if item["stage"] == "keyword_judge"]
    assert entry.get("overrun", False) is (defect == "slow")


@pytest.mark.asyncio
async def test_a_job_that_forbids_the_cloud_is_never_shown_to_a_cloud_judge(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []
    asked: list[bool] = []

    def admission(*, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        assert original_prompt_sha256 == original_prompt_envelope("j", SCENE).sha256
        asked.append(allow_cloud)
        return None if allow_cloud else "cloud_not_allowed"

    judge = judge_replying("affirmed", calls=calls)
    built = rig(planner([json.dumps(reply(*unbound()))], wire="v16")[0])
    built._reference_verifier, built._reference_admission = judge, admission
    built._cloud_authorized = True
    job = context(SCENE)
    plan = await built.plan(job)
    assert plan.untrusted.judge_first is False and len(plan.keyword_set.requested) == 2
    for allowed in (False, True):
        wished = replace(job, submission=replace(job.submission, allow_cloud=allowed))
        judged = built.judge_untrusted(wished, plan)
        assert len(judged.keyword_set.requested) == (2 if allowed else 0)
        record = judged.keyword_judge_record["judge"]
        assert record["failure"] == (None if allowed else "cloud_not_allowed")
        assert record["calls"] == len(calls) == int(allowed)
    # The profile's own cloud switch withdraws the permission too.
    built._cloud_authorized = False
    assert built.judge_untrusted(wished, plan).keyword_set.requested == ()
    assert asked == [False, True, False] and len(calls) == 1
    # The whole job goes on, searches nothing and keeps its untrusted state.
    ended, stages, knowledge = await generated(tmp_path, judge=judge, admission=admission)
    assert ended.state is GenerationJobState.COMPLETED_UNVERIFIED and len(calls) == 1
    assert ended.record["retrieval"]["references"] == 0
    assert knowledge.requests == [] and stages.calls["generate_args"][0][2] == ()


# --- the invariant ------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code", [item for item in get_args(PlannerIssueCode) if item.startswith("binding_")]
)
async def test_every_binding_code_costs_only_the_items_it_names(code: str) -> None:
    """The recorded evidence of a real refused reply, relabelled with each code of the list."""

    outcome = await planned(SCENE, reply(*unbound()))
    attempt = outcome.ledger.planner_attempts[-1]
    issue = next(item for item in attempt.detail.issues if item.code == "binding_unbound")
    named = issue.model_copy(update={"code": code, "item": 3, "target_item": 1})
    counts = {"issue_count": 1, "blocking_issue_count": 1}
    detail = attempt.detail.model_copy(update={"issues": (named,), **counts})
    ledger = outcome.ledger.model_copy(
        update={"planner_attempts": (attempt.model_copy(update={"detail": detail}),)}
    )
    spans = contained_entity_spans(ledger, original_prompt_envelope("j", SCENE))
    # An ambiguous negative scope is the one code that never emptied a ledger.
    kept = {"a red cat", "a blue bird"} if code == "binding_negative_scope" else {"a red cat"}
    assert {SCENE[start:end] for start, end in spans} == kept


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", [False, True], ids=["generation", "edit"])
@pytest.mark.parametrize("route", ["standalone", "merged"])
async def test_a_selector_that_names_a_missing_row_refuses_only_what_exists(
    route: str, edit: bool
) -> None:
    if route == "standalone":
        _, prompt, _, recorded, _ = next(item for item in replay_cases() if item[0] == "obj-02-r3")
        body = copy.deepcopy(recorded)
        rows = len(body["requirements"])
        body["source_selectors"][0]["source_target"] = rows
        outcome = await planned(prompt, body, edit=edit)
    else:
        prompt, plan = SCENE, merged_plan(*things(), link("beside", 0, 1))
        rows = len(plan["requirements"])
        plan["source_selectors"] = [
            {
                "segment": 0,
                "excerpt": "under",
                "edit_carrier": 3,
                "source_target": 9,
                "retained_anchors": [1],
            }
        ]
        built = rig(object_planner())
        built._merged = merged_step(MergedVlmDouble(gold={}, plan=plan))
        built._merged_edit_target = TARGET
        outcome = await built.plan(edit_context(prompt) if edit else context(prompt))
    issues = [
        issue
        for attempt in outcome.ledger.planner_attempts
        if attempt.detail is not None
        for issue in attempt.detail.issues
    ]
    assert any(issue.target_item is not None and issue.target_item >= rows for issue in issues)
    assert_no_plan(outcome.ledger)
    contained_entity_spans(outcome.ledger, original_prompt_envelope("j", prompt))
    if edit:
        assert outcome.untrusted is None or mentions(outcome) == set()


def test_a_cut_detail_names_nothing() -> None:
    """What the cut left out could have refused any row."""

    ledger = refused_ledger()
    attempt = ledger.planner_attempts[-1]
    detail = attempt.detail
    cut = {"omitted_items": 0, "omitted_issues": 1, "omitted_uncovered": 0}
    recorded = PlannerAttemptDetail.model_validate(
        {**detail.model_dump(), "issue_count": detail.issue_count + 1, "truncation": cut}
    )
    changed = ledger.model_copy(
        update={"planner_attempts": (attempt.model_copy(update={"detail": recorded}),)}
    )
    original = original_prompt_envelope("j", SCENE)
    assert contained_entity_spans(ledger, original)
    assert contained_entity_spans(changed, original) == ()


@pytest.mark.asyncio
async def test_the_quotes_come_from_the_reply_the_ledger_settled_from() -> None:
    """An unreadable repair leaves the first reply standing, and so does a repair set aside."""

    good = json.dumps(reply(*unbound()))
    service, _ = planner([good, "not json"], wire="v16", repair=1)
    outcome = await rig(service).plan(context(SCENE))
    assert len(outcome.ledger.planner_attempts) == 2
    assert mentions(outcome) == {"a red cat", "a blue bird"}

    first = (await planned(SCENE, reply(*unbound()))).ledger
    other = (await planned(SCENE, reply(thing("a green tree"), thing("a grey tree")))).ledger
    both = first.model_copy(
        update={"planner_attempts": (*first.planner_attempts, *other.planner_attempts)}
    )
    note = LedgerDiagnostic(code=REPAIR_UNTRUSTED_CODE, message="labelled")
    aside = both.model_copy(update={"diagnostics": (*both.diagnostics, note)})
    original = original_prompt_envelope("j", SCENE)
    assert planner_entity_quotes(both, contained_in=original) == ("a green tree",)
    assert planner_entity_quotes(aside, contained_in=original) == ("a red cat", "a blue bird")


@pytest.mark.asyncio
async def test_a_thing_that_depends_on_a_failed_one_is_refused_too() -> None:
    """Today's contract lets no entity depend on another; the reader does not rely on that."""

    outcome = await planned(SCENE, reply(*unbound()))
    detail = outcome.ledger.planner_attempts[-1].detail
    assert _refused_items(detail) == {2, 3}
    items = list(detail.items)
    items[1] = items[1].model_copy(update={"depends_on": (2,)})
    assert _refused_items(detail.model_copy(update={"items": tuple(items)})) == {1, 2, 3}
    # Through a chain, a cycle, and a dependency on no row at all.
    items[0] = items[0].model_copy(update={"depends_on": (1,)})
    assert _refused_items(detail.model_copy(update={"items": tuple(items)})) == {0, 1, 2, 3}
    items[0] = items[0].model_copy(update={"depends_on": (40,)})
    items[1] = items[1].model_copy(update={"depends_on": None})
    assert 0 in _refused_items(detail.model_copy(update={"items": tuple(items)}))


@pytest.mark.parametrize(
    ("failed", "kept"),
    [(0, set()), (1, set()), (2, {"a red cat", "red cat"})],
    ids=["outer", "inner", "neither"],
)
def test_a_refused_place_withholds_the_places_inside_and_around_it(
    failed: int, kept: set[str]
) -> None:
    """Two nested places share text, so the failure of one leaves neither; else both stand."""

    ledger = refused_ledger()
    attempt = ledger.planner_attempts[-1]
    detail = attempt.detail
    outer, inner, *rest = detail.items
    nested = inner.model_copy(update={"start": outer.start + 2, "end": outer.end})
    unbound_issue = next(item for item in detail.issues if item.code == "binding_unbound")
    named = unbound_issue.model_copy(update={"item": failed})
    recorded = detail.model_copy(
        update={
            "items": (outer, nested, *rest),
            "issues": (named,),
            "issue_count": 1,
            "blocking_issue_count": 1,
        }
    )
    changed = ledger.model_copy(
        update={"planner_attempts": (attempt.model_copy(update={"detail": recorded}),)}
    )
    spans = contained_entity_spans(changed, original_prompt_envelope("j", SCENE))
    assert {SCENE[start:end] for start, end in spans} == kept


@pytest.mark.asyncio
async def test_another_prompt_never_reads_these_offsets() -> None:
    outcome = await planned(SCENE, reply(*unbound()))
    assert contained_entity_spans(outcome.ledger, original_prompt_envelope("j", SCENE))
    assert contained_entity_spans(outcome.ledger, original_prompt_envelope("j", SCENE + "s")) == ()


@functools.cache
def refused_ledger() -> Any:
    """The real ledger of one refused reply, whose recorded detail a test then replaces."""

    return asyncio.run(planned(SCENE, reply(*unbound()))).ledger


INDEX = st.integers(0, 7) | st.sampled_from((40, MAX_LEDGER_REQUIREMENTS - 1))


@st.composite
def details(draw: Any) -> PlannerAttemptDetail:
    """Details their model accepts, although no reply could mean them."""

    items = []
    for index in range(draw(st.integers(1, 6))):
        start = draw(st.none() | st.integers(0, len(SCENE) + 5))
        place = (
            {"excerpt_length": 3, "excerpt_sha256": "a" * 64}
            if start is None
            else {"start": start, "end": start + draw(st.integers(1, 12))}
        )
        items.append(
            PlannerDetailItem(
                index=index,
                segment=0,
                kind=draw(st.sampled_from(("entity", "entity", "relation", "negative"))),
                depends_on=draw(
                    st.none() | st.lists(INDEX, max_size=2, unique=True).map(sorted).map(tuple)
                ),
                duplicate_of=draw(st.none() | st.integers(0, index - 1)) if index else None,
                negative_target=draw(st.none() | INDEX | st.just("none")),
                **place,
            )
        )
    drawn = draw(
        st.lists(
            st.builds(
                lambda code, item, target, dependent: PlannerDetailIssue(
                    code=code,
                    blocking=code in BLOCKING_PLANNER_ISSUES,
                    item=item,
                    segment=0,
                    target_item=target,
                    dependent_item=dependent,
                ),
                st.sampled_from(("binding_unbound", "binding_negative_scope", "segment_uncovered")),
                st.none() | INDEX,
                st.none() | INDEX,
                st.none() | INDEX,
            ),
            max_size=2,
        )
    )
    issues = tuple(sorted(drawn, key=lambda issue: issue.sort_key()))
    return PlannerAttemptDetail(
        items=tuple(items),
        issues=issues,
        uncovered=(),
        item_count=len(items),
        issue_count=len(issues),
        blocking_issue_count=sum(issue.blocking for issue in issues),
        uncovered_count=0,
    )


def junk() -> st.SearchStrategy[Any]:
    """Values of any shape, most of them wrong for whatever field they replace."""

    plain = st.none() | st.booleans() | st.integers(-1, 10**9) | st.floats() | st.text(max_size=2)
    return plain | st.lists(plain, max_size=2) | st.tuples(plain, plain) | st.builds(object)


def spoiled(draw: Any, detail: PlannerAttemptDetail) -> Any:
    """The same detail with one field of one row, issue or the detail itself replaced by junk."""

    where = draw(st.sampled_from(("all", "detail", "items", "issues")))
    if where == "all":
        return draw(junk())
    if where == "detail" or not getattr(detail, where):
        name = draw(st.sampled_from(("items", "issues", "item_count", "truncation")))
        return detail.model_copy(update={name: draw(junk())})
    rows = list(getattr(detail, where))
    at = draw(st.integers(0, len(rows) - 1))
    name = draw(st.sampled_from(sorted(type(rows[at]).model_fields)))
    rows[at] = rows[at].model_copy(update={name: draw(junk())})
    return detail.model_copy(update={where: tuple(rows)})


def failed_rows(detail: PlannerAttemptDetail) -> set[int]:
    """The rows a failure reaches, computed apart from the source as reachability in a graph."""

    known = {item.index for item in detail.items}
    reach: dict[int, set[int]] = {index: set() for index in known}
    open_rows: list[int] = []
    for item in detail.items:
        for target in item.depends_on or ():
            if target in known:
                reach[target].add(item.index)
            else:
                open_rows.append(item.index)
        for other in (item.duplicate_of, item.negative_target):
            if isinstance(other, int) and other in known:
                reach[item.index].add(other)
    for issue in detail.issues:
        if issue.code == "binding_unbound":
            named = {issue.item, issue.target_item, issue.dependent_item}
            open_rows.extend(named & known)
            # A row that depends on a named row that is absent is already open.
    failed: set[int] = set()
    while open_rows:
        index = open_rows.pop()
        if index not in failed:
            failed.add(index)
            open_rows.extend(reach[index])
    return failed


@given(data=st.data(), detail=details(), spoil=st.booleans())
def test_property_any_recorded_detail_is_read_without_error_and_without_failed_items(
    data: st.DataObject, detail: PlannerAttemptDetail, spoil: bool
) -> None:
    ledger = refused_ledger()
    recorded = spoiled(data.draw, detail) if spoil else detail
    attempt = ledger.planner_attempts[-1].model_copy(update={"detail": recorded})
    changed = ledger.model_copy(update={"planner_attempts": (attempt,)})
    original = original_prompt_envelope("j", SCENE)
    spans = contained_entity_spans(changed, original)
    if spoil and not spans:
        return
    failed = failed_rows(recorded)
    places = {
        item.index: (item.start, item.end)
        for item in recorded.items
        if item.kind.value == "entity" and item.start is not None and item.end <= len(SCENE)
    }
    assert set(spans) <= {place for index, place in places.items() if index not in failed}
    taken = {letter for index in failed & places.keys() for letter in range(*places[index])}
    assert not any(taken.intersection(range(*span)) for span in spans)
    # A thing whose letters no other thing shares is never lost with its neighbours.
    for index, place in places.items():
        rest = {n for other in places.keys() - {index} for n in range(*places[other])}
        if index not in failed and not rest.intersection(range(*place)):
            assert place in spans
    quotes = planner_entity_quotes(changed, contained_in=original)
    build_untrusted_plan(changed, original=original, settings=settings_with(), model_quotes=quotes)


@given(
    drawn=st.lists(
        st.tuples(
            # "ca" stands inside "cat" only, "on" stands twice, "absent" is not in the prompt.
            st.sampled_from(("cat", "bird", "tree", "lamp", "boat", "ca", "on", "absent")),
            st.sampled_from(("entity", "relation", "attribute")),
            st.lists(st.integers(0, 6), max_size=2, unique=True),
            st.sampled_from(("object_add", "attribute")),
        ),
        min_size=2,
        max_size=7,
    )
)
def test_property_a_failed_item_and_its_dependants_name_nothing(
    drawn: list[tuple[str, str, list[int], str]],
) -> None:
    prompt = "cat on tree on boat with lamp and bird"
    entities = [index for index, item in enumerate(drawn) if item[1] == "entity"]
    rows = []
    for word, kind, picks, change in drawn:
        targets = sorted({entities[pick % len(entities)] for pick in picks}) if entities else []
        if kind == "entity":
            rows.append(thing(word, change_kind=change))
        elif targets:
            rows.append(link(word, *targets, kind=kind, change="attribute"))
        else:
            rows.append(link(word, kind=kind, change="attribute"))
    service, _ = planner([json.dumps(reply(*rows))], wire="v16")
    ledger = asyncio.run(service_plan(service, prompt)).ledger
    original = original_prompt_envelope("reading-1", prompt)
    spans = contained_entity_spans(ledger, original)
    if ledger.requirements:
        assert spans == ()
        return
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    named = {prompt[start:end] for start, end in spans}
    # Only a text the reply itself declared as a thing, with one reading of it.
    readings: dict[str, set[str]] = {}
    for word, kind, _picks, change in drawn:
        if kind == "entity":
            readings.setdefault(word, set()).add(change)
    unplaceable = {"on", "absent"}
    assert named <= {word for word, seen in readings.items() if len(seen) == 1} - unplaceable
    if not any(code.startswith("binding_") for code in codes(ledger)):
        return
    plan = build_untrusted_plan(
        ledger,
        original=original,
        settings=settings_with(max_keywords=4),
        model_quotes=planner_entity_quotes(ledger, contained_in=original),
    )
    assert {item.query for item in plan.keyword_set.keywords} <= named
    assert plan.exposed == {item.keyword_id for item in plan.keyword_set.keywords}
