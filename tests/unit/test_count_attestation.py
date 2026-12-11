"""Decision 295 F4 (R-073, R-050): the verifier attests a final count only on a qualified route.

The route returns the coordinator suite's passed pipeline result with a test-only count
reading copied onto its verifier check, and the stored authorization is a test-only plan
stand-in. These are labelled doubles: no live editor, verifier or count evidence.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import bound_settings, suite_route, with_english_carrier
from test_automatic_config import AUTOMATIC_PROFILES, ROOT
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import (
    _with_job,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateExecutionContext,
    candidate_settings_from_runtime,
)
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.count_observation import CountBound, CountObservation
from image_correction.language_fields import CountReading
from tests.support.field_readings import observe_count

SERVICE = "route0"


def count_plan(
    *,
    kind: str = "count",
    text: str = "2 apples",
    named: tuple[str, ...] = ("q1",),
    extra_requirements: tuple[dict[str, Any], ...] = (),
    global_edit: bool = False,
    depends_on: Any = ("q0",),
    entity: str = "apples",
) -> dict[str, Any]:
    """A test-only stored plan: one ADD of an unobserved entity bound to requirement q1.

    The COUNT requirement q1 is bound (``depends_on``) to the ENTITY requirement q0.
    """

    regions = [{"id": "r1", "kind": "placement", "target_entity_ids": ["e1"]}]
    edits: list[dict[str, Any]] = [
        {
            "operation": "add",
            "target_entity_ids": ["e1"],
            "region_ids": ["r1"],
            "requirement_ids": list(named),
        }
    ]
    if global_edit:
        regions.append({"id": "r2", "kind": "global", "target_entity_ids": []})
        edits.append(
            {
                "operation": "global",
                "target_entity_ids": [],
                "region_ids": ["r2"],
                "requirement_ids": ["q1"],
            }
        )
    return {
        "requirements": [
            {"id": "q0", "kind": "entity", "text": entity, "depends_on": []},
            {"id": "q1", "kind": kind, "text": text, "depends_on": list(depends_on)},
            *extra_requirements,
        ],
        "entities": [{"id": "e1", "visibility": "not_observed"}],
        "regions": regions,
        "edits": edits,
    }


def payload_for(plan: dict[str, Any], evidence: Any = None, *, readings: dict[str, CountReading]):
    """A test-only stored authorization; ``evidence`` stands for ``support_request.evidence``."""

    request: dict[str, Any] = {
        "reviewed_plan": {"plan": plan},
        "evidence": with_english_carrier(evidence, plan, ("en",), readings=readings),
    }

    def build(service_id: str) -> bytes:
        return json.dumps({"service": service_id, "support_request": request}).encode()

    return build


def counted_result(
    job_id: str,
    *,
    model_reading: CountReading | None,
    text: str = "2 apples",
    bound: CountBound = CountBound.EXACT,
    requested: int | None = 2,
    observed: int | None = 2,
    provenance: dict[str, Any] | None = None,
    count: CountObservation | bool | None = True,
    multipass: bool = False,
    extra_checks: tuple[tuple[str, CountObservation], ...] = (),
    entities: tuple[str, ...] = ("apples",),
) -> CorrectionPipelineResult:
    """The suite's passed result whose q1 check carries a count reading (test-only).

    ``count=True`` records ``observe_count`` of the arguments with the bound ``entities``,
    standing for a verifier request that carried the item's plan binding
    (``count_bindings``). Any other value is copied unvalidated (``model_copy``), standing
    for a forged or corrupted in-memory result.
    ``extra_checks`` adds satisfied copies of the q1 check for other requirement ids.
    """

    base = passed_result(job_id)
    visual = base.visual_report
    assert visual is not None
    reading = (
        observe_count(text, bound, requested, observed, entities, reading=model_reading)
        if count is True
        else count
    )
    checks = tuple(
        check.model_copy(update={"count": reading}) if check.requirement_id == "q1" else check
        for check in visual.payload.checks
    )
    (first,) = (check for check in checks if check.requirement_id == "q1")
    checks += tuple(
        first.model_copy(update={"requirement_id": requirement_id, "count": extra})
        for requirement_id, extra in extra_checks
    )
    # Validated again so the relation is re-derived from the verifier identities.
    trusted = type(visual.provenance).model_validate(
        {
            **visual.provenance.model_dump(exclude={"relation"}),
            "prompt_revision": "OBSERVATION_VERIFY_V08",
            **(provenance or {}),
        }
    )
    report = visual.model_copy(
        update={
            "payload": visual.payload.model_copy(update={"checks": checks}),
            "provenance": trusted,
        }
    )
    update: dict[str, Any] = {"visual_report": report}
    if multipass:
        update["multipass"] = (base,)
    return _with_job(base.model_copy(update=update), job_id)


async def run(
    project_tmp: Path,
    job_id: str,
    result: CorrectionPipelineResult,
    *,
    readings: dict[str, CountReading],
    plan: dict[str, Any] | None = None,
    count_pass: str | None = "count_verified",
    automatic: bool = True,
    placement: bool = False,
    evidence: Any = None,
    qualification: Any = None,
    count_route: str | None = None,
) -> tuple[Any, Any]:
    """``qualification`` replaces the suite's stood-in qualified route (count_verified);
    ``count_route`` overrides the configured route (default: vlm with a qualification)."""

    if qualification is None and count_pass == "count_verified":
        qualification = suite_route()
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=payload_for(plan or count_plan(), evidence, readings=readings),
        candidate_review_mode="automatic" if automatic else None,
    )
    if placement:
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
        )

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    chosen = replace(
        automatic_settings(SERVICE) if automatic else settings(SERVICE),
        automatic_count_pass=count_pass,
        count_qualification=qualification,
        count_route=count_route or ("vlm" if qualification is not None else "none"),
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=chosen,
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


def assert_g17(store: Any, final: Any) -> None:
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "G17"
    assert record["passed_automated_checks"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", [False])
async def test_a_typed_match_on_a_count_verified_route_passes(
    project_tmp: Path, placement: bool
) -> None:
    # Decision 502: an automatic box placement (an AUTOMATIC_PLACEMENT record) passes only after
    # the independent post-edit verification, so that row moved to
    # test_placement_verification_coordinator (E1 with real stored placement evidence).
    store, final = await run(
        project_tmp,
        f"f4-pass-{placement}",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        placement=placement,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert final.state is CorrectionJobState.COMPLETED
    assert final.reason_code == "candidate_accepted_automatically"
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "automatic_pass"
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record["reason_codes"]
    # Decision 502: the key exists only on an automatic placement pass.
    assert "placement_verification" not in record


# ATK-AUTH-06 (R-256): the suite's vlm qualification under another configured route is not that
# route's attestation. Routes claude, sam and agreement attest only through their reader (a
# coordinator without one is a setup error: test_every_attesting_reader_route_needs_its_reader
# _at_startup), so those rows live with the readers: test_another_route_kinds_qualification_
# makes_no_call (claude) and test_sam_count_attestation (sam, agreement).


@pytest.mark.asyncio
@pytest.mark.parametrize("count_pass", [None, "completed_unverified_only"])
async def test_an_undeclared_route_keeps_g17(project_tmp: Path, count_pass: str | None) -> None:
    store, final = await run(
        project_tmp,
        f"f4-off-{count_pass}",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        count_pass=count_pass,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", [False, True])
@pytest.mark.parametrize("count_route", ["none", "vlm"])
async def test_route_none_and_qualify_only_never_attest_an_add_count(
    project_tmp: Path, placement: bool, count_route: str
) -> None:
    # ATK-AUTH-01/06, decisions 316(2), 320(4): the same typed match that passes on a
    # qualified route (test_a_typed_match_on_a_count_verified_route_passes), for a box ADD
    # placement job too, ends at G17 under route none or a qualify_only route, naming why.
    from image_correction.candidate_coordinator import COUNT_ROUTE_NONE, COUNT_ROUTE_UNQUALIFIED

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        f"f4-route-{count_route}-{placement}",
        SERVICE,
        authorization_payload=payload_for(
            count_plan(),
            None,
            readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
        ),
        candidate_review_mode="automatic",
    )
    if placement:
        store.add_artifact(
            job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
        )
    result = counted_result(
        "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, lambda ctx: _with_job(result, ctx.job_id), lambda: None),),
        settings=automatic_settings(SERVICE, count_route=count_route),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert_g17(store, final)
    reasons = disposition(store, final.job_id)["reason_codes"]
    assert (COUNT_ROUTE_NONE if count_route == "none" else COUNT_ROUTE_UNQUALIFIED) in reasons
    assert FINAL_COUNT_VERIFIER_ATTESTED not in reasons


@pytest.mark.asyncio
async def test_a_manual_reviewer_still_counts_by_hand(project_tmp: Path) -> None:
    _, final = await run(
        project_tmp,
        "f4-manual",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        automatic=False,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert final.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED


RESULTS = {
    # A word numeral of another language has no reader: a match, but untyped.
    "untyped": lambda: counted_result("j", text="zwei Äpfel", model_reading=None),
    # Finding B: a lenient bound the reply chose never attests (surplus and deficit).
    "at_least_surplus": lambda: counted_result(
        "j",
        bound=CountBound.AT_LEAST,
        requested=2,
        observed=5,
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "at_most_deficit": lambda: counted_result(
        "j",
        bound=CountBound.AT_MOST,
        requested=2,
        observed=1,
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "unquantified": lambda: counted_result(
        "j", text="apples", bound=CountBound.UNQUANTIFIED, requested=None, model_reading=None
    ),
    "relative": lambda: counted_result(
        "j",
        bound=CountBound.RELATIVE,
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "no_count": lambda: counted_result("j", count=None, model_reading=None),
    # RequirementCheck refuses SATISFIED with a surplus or no observed count.
    "surplus": lambda: counted_result(
        "j",
        count=observe_count(
            "2 apples",
            CountBound.EXACT,
            2,
            4,
            ("apples",),
            reading=CountReading("total", 2, None, "single", False, "apples"),
        ),
        model_reading=None,
    ),
    "unknown": lambda: counted_result(
        "j",
        count=observe_count(
            "2 apples",
            CountBound.EXACT,
            2,
            None,
            ("apples",),
            reading=CountReading("total", 2, None, "single", False, "apples"),
        ),
        model_reading=None,
    ),
    "v02": lambda: counted_result(
        "j",
        provenance={"prompt_revision": "OBSERVATION_VERIFY_V02"},
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "v06": lambda: counted_result(
        "j",
        provenance={"prompt_revision": "V06"},
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "replay": lambda: counted_result(
        "j",
        provenance={"evidence_source": "reviewed_replay", "replay_reviewed": True},
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "same_model": lambda: counted_result(
        "j",
        provenance={"verifier_provider_id": "qwen", "verifier_model_id": "qwen3.5-2b"},
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "other_candidate": lambda: counted_result(
        "j",
        provenance={"candidate_sha256": "f" * 64},
        model_reading=CountReading("total", 2, None, "single", False, "apples"),
    ),
    "multipass": lambda: counted_result(
        "j", multipass=True, model_reading=CountReading("total", 2, None, "single", False, "apples")
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(RESULTS))
async def test_any_doubtful_reading_or_provenance_keeps_g17(project_tmp: Path, name: str) -> None:
    store, final = await run(
        project_tmp,
        f"f4-{name}",
        RESULTS[name](),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


# A second COUNT requirement bound to its own ENTITY (test-only).
PEARS = (
    {"id": "q8", "kind": "entity", "text": "pears", "depends_on": []},
    {"id": "q9", "kind": "count", "text": "2 pears", "depends_on": ["q8"]},
)


PLANS = {
    "edit_names_no_count": lambda: count_plan(named=()),
    "requirement_not_count": lambda: count_plan(kind="attribute"),
    "unchecked_count": lambda: count_plan(extra_requirements=PEARS),
    # Finding B: the application reads the stored text; the reply's number must equal it.
    "text_asks_another_number": lambda: count_plan(text="3 apples"),
    "text_states_no_number": lambda: count_plan(text="apples"),
    "text_unreadable": lambda: count_plan(text="2 dozen apples"),
    "duplicate_count_id": lambda: count_plan(
        extra_requirements=(
            {"id": "q1", "kind": "count", "text": "2 apples", "depends_on": ["q0"]},
        )
    ),
    # I3 (finding H1): the count is bound by id to the ENTITY whose recorded text it counts.
    "unbound_count": lambda: count_plan(depends_on=()),
    "bound_to_unknown_id": lambda: count_plan(depends_on=("q7",)),
    "bound_to_a_count": lambda: count_plan(depends_on=("q1",)),
    "bound_as_string": lambda: count_plan(depends_on="q0"),
    "no_binding_field": lambda: {
        **count_plan(),
        "requirements": [
            {"id": "q0", "kind": "entity", "text": "apples"},
            {"id": "q1", "kind": "count", "text": "2 apples"},
        ],
    },
    "global_edit": lambda: count_plan(global_edit=True),
    "named_as_string": lambda: {
        **count_plan(),
        "edits": [{**count_plan()["edits"][0], "requirement_ids": "q1"}],
    },
}


PLAN_READINGS = {
    key: {"q1": CountReading("total", 2, None, "single", False, "apples")} for key in PLANS
}
PLAN_READINGS.update(
    {
        "text_asks_another_number": {
            "q1": CountReading("total", 3, None, "single", False, "apples")
        },
        "text_states_no_number": {},
        "text_unreadable": {},
    }
)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(PLANS))
async def test_a_plan_the_reading_does_not_cover_keeps_g17(project_tmp: Path, name: str) -> None:
    store, final = await run(
        project_tmp,
        f"f4-plan-{name}",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        plan=PLANS[name](),
        readings=PLAN_READINGS[name],
    )
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_an_english_word_numeral_attests_like_digits(project_tmp: Path) -> None:
    # A labelled model reading supplies the integer and noun; source words add no gate.
    store, final = await run(
        project_tmp,
        "f4-word",
        counted_result(
            "j",
            text="two apples",
            model_reading=CountReading("total", 2, None, "single", False, "apples"),
        ),
        plan=count_plan(text="two apples"),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert final.state is CorrectionJobState.COMPLETED
    assert FINAL_COUNT_VERIFIER_ATTESTED in disposition(store, final.job_id)["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("entity", ["pears", "red apples"])
async def test_entity_label_text_cannot_override_the_checked_noun(
    project_tmp: Path, entity: str
) -> None:
    _store, final = await run(
        project_tmp,
        "model-noun-label",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        plan=count_plan(entity=entity),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert final.state is CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_the_model_noun_does_not_need_a_verifier_entity_label(project_tmp: Path) -> None:
    _store, final = await run(
        project_tmp,
        "model-noun-only",
        counted_result(
            "j",
            entities=(),
            model_reading=CountReading("total", 2, None, "single", False, "apples"),
        ),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert final.state is CorrectionJobState.COMPLETED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("index", "text"),
    list(
        enumerate(
            [
                # Finding G1: the reply labels each "exactly 2" and counts 2; the application's
                # exact count grammar reads no total, so I1 keeps G17.
                "fewer than 2 apples",
                "more than two apples",
                "not two apples",
                "höchstens 2 Äpfel",
                "at least 2 apples",
                "2 apples on the table",
            ]
        )
    ),
)
async def test_a_text_without_a_registered_model_reading_keeps_g17(
    project_tmp: Path, index: int, text: str
) -> None:
    # A forged typed reading still meets the attestation: the plan carries no planner reading of
    # this text (the ledger has no count fields), so no total is attested from its words.
    forged = observe_count(
        "2 apples",
        CountBound.EXACT,
        2,
        2,
        ("apples",),
        reading=CountReading("total", 2, None, "single", False, "apples"),
    )
    assert forged.typed and forged.form is CountBound.EXACT
    result = counted_result("j", count=forged, model_reading=None)
    store, final = await run(
        project_tmp, f"f4-g1-{index}", result, plan=count_plan(text=text), readings={}
    )
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("index", "text"),
    list(
        enumerate(
            [
                # Finding H1 (I3): the reply labels each "exactly 2" and counts 2; the counted
                # noun is not the bound entity's recorded text "apples", so G17 stays.
                "2 apples removed",
                "2 apples missing",
                "2 apples gone",
                "2 apples short",
                "2 apples apiece",
            ]
        )
    ),
)
async def test_a_count_of_another_noun_than_the_bound_entity_keeps_g17(
    project_tmp: Path, index: int, text: str
) -> None:
    # A forged typed reading still meets the attestation (no planner reading of this text).
    forged = observe_count(
        "2 apples",
        CountBound.EXACT,
        2,
        2,
        ("apples",),
        reading=CountReading("total", 2, None, "single", False, "apples"),
    )
    assert forged.typed and forged.form is CountBound.EXACT
    result = counted_result("j", count=forged, model_reading=None)
    store, final = await run(
        project_tmp, f"f4-h1-{index}", result, plan=count_plan(text=text), readings={}
    )
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("both", [False, True])
async def test_a_location_tail_no_longer_attests(project_tmp: Path, both: bool) -> None:
    # This complete fixture has no registered model reading, with the place bound too
    # or as a ledger entity only. Location words cannot provide missing evidence.
    text = "2 apples on the table"
    table = {"id": "q5", "kind": "entity", "text": "a table", "depends_on": []}
    entities = ("a table", "apples") if both else ("apples",)
    plan = count_plan(
        text=text, depends_on=("q5", "q0") if both else ("q0",), extra_requirements=(table,)
    )
    result = counted_result("j", text=text, entities=entities, model_reading=None)
    store, final = await run(project_tmp, f"f4-location-{both}", result, plan=plan, readings={})
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("second_typed", [False, True])
async def test_every_count_check_must_attest(project_tmp: Path, second_typed: bool) -> None:
    # Finding E: one typed and one untyped COUNT check never attest together.
    second = observe_count(
        "2 pears" if second_typed else "zwei Birnen",
        CountBound.EXACT,
        2,
        2,
        ("pears",),
        reading=CountReading("total", 2, None, "single", False, "pears") if second_typed else None,
    )
    assert second.typed is second_typed
    plan = count_plan(
        extra_requirements=(
            PEARS[0],
            {"id": "q2", "kind": "count", "text": "2 pears", "depends_on": ["q8"]},
        )
    )
    store, final = await run(
        project_tmp,
        f"f4-mixed-{second_typed}",
        counted_result(
            "j",
            extra_checks=(("q2", second),),
            model_reading=CountReading("total", 2, None, "single", False, "apples"),
        ),
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q2": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    if second_typed:
        assert final.state is CorrectionJobState.COMPLETED
        return
    # G17 refuses the pass. The forged q2 check is outside the fixture's frozen
    # requirements, so the ranked candidate is not deliverable (failed, not unverified).
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "G17"
    assert record["passed_automated_checks"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enforcement", "qualification"),
    [
        ("verifier_status", "suite"),
        # The fixture's count is a judge reading (gemini judge-model at V06, no count
        # revision), so no qualification admits it, not even one naming that verifier; the
        # attested positive path is the shared F4 one
        # (test_a_typed_match_on_a_count_verified_route_passes).
        ("qualified_route", "fixture_verifier"),
        ("qualified_route", "suite"),
        ("qualified_route", None),
    ],
)
async def test_an_editor_placed_count_needs_the_route_unless_relaxed(
    project_tmp: Path, enforcement: str, qualification: str | None
) -> None:
    # Pre-mortem flaw 2 (ATK-AUTH-05, decision 317(1)): under qualified_route every COUNT row
    # of an editor-placed ADD goes through route admission, with no result-gate short cut;
    # verifier_status keeps decision 291a (the result gate owns the count) and labels the
    # pass count_basis_verifier_status.
    from count_qualification_doubles import ENGLISH_SIGNATURES
    from test_editor_placed_coordinator import add_authorization, editor_placed_result

    from image_correction.candidate_coordinator import COUNT_BASIS_VERIFIER_STATUS
    from image_correction.count_qualification import QualifiedCountRoute, QualifiedKind

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        f"f4-editor-placed-{enforcement}-{qualification}",
        SERVICE,
        authorization_payload=add_authorization,
        candidate_review_mode="automatic",
    )
    result = editor_placed_result("visual")

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    if qualification is None:
        chosen = automatic_settings(SERVICE, count_route="vlm", editor_placed_count=enforcement)
    else:
        # Test-only: a qualification double of the fixture's own verifier and revision.
        route_double = (
            suite_route()
            if qualification == "suite"
            else QualifiedCountRoute(
                report_sha256="a" * 64,
                route_sha256="b" * 64,
                route_kind="vlm",
                provider_id="gemini",
                model_id="judge-model",
                kinds=(QualifiedKind("total", "V06", 9),),
                language_sets=ENGLISH_SIGNATURES,
            )
        )
        chosen = automatic_settings(
            SERVICE,
            automatic_count_pass="count_verified",
            count_qualification=route_double,
            editor_placed_count=enforcement,
        )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None, mask_free=True),),
        settings=chosen,
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    record = disposition(store, final.job_id)
    if enforcement == "verifier_status":
        assert final.state is CorrectionJobState.COMPLETED
        assert record["passed_automated_checks"] is True
        assert COUNT_BASIS_VERIFIER_STATUS in record["reason_codes"]
        assert FINAL_COUNT_VERIFIER_ATTESTED not in record["reason_codes"]
    else:
        assert_g17(store, final)
        assert COUNT_BASIS_VERIFIER_STATUS not in record["reason_codes"]


@pytest.mark.asyncio
async def test_an_editor_placed_pass_is_not_counted_twice(project_tmp: Path) -> None:
    # Decision 291a owns the editor-placed count inside the result gate under
    # verifier_status; F4 never adds its own attestation on top.
    from test_editor_placed_coordinator import add_authorization, editor_placed_result

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "f4-editor-placed",
        SERVICE,
        authorization_payload=add_authorization,
        candidate_review_mode="automatic",
    )
    result = editor_placed_result("visual")

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None, mask_free=True),),
        settings=automatic_settings(
            SERVICE, automatic_count_pass="count_verified", editor_placed_count="verifier_status"
        ),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED not in record["reason_codes"]


def removal_plan(*, named: str, unrelated_count: bool = False) -> dict[str, Any]:
    """A test-only stored F2 plan: one REMOVE on a ``count`` region of visible cups.

    ``named="q2"`` is a T2 removal ("Remove one of the cups", an ATTRIBUTE item);
    ``named="q1"`` is a T1 removal owned by the COUNT item q1. ``unrelated_count`` adds
    the matched COUNT item q1 about apples while the T2 edit still names q2.
    """

    requirements: list[dict[str, Any]] = [
        {"id": "q3", "kind": "entity", "text": "cups", "depends_on": []},
        {"id": "q2", "kind": "attribute", "text": "Remove one of the cups", "depends_on": ["q3"]},
    ]
    if named == "q1":
        requirements.append({"id": "q1", "kind": "count", "text": "2 cups", "depends_on": ["q3"]})
    elif unrelated_count:
        requirements += [
            {"id": "q0", "kind": "entity", "text": "apples", "depends_on": []},
            {"id": "q1", "kind": "count", "text": "2 apples", "depends_on": ["q0"]},
        ]
    return {
        "requirements": requirements,
        "entities": [{"id": "e1", "visibility": "visible"}],
        "regions": [
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "selection": "count",
                "selection_count": 1,
            }
        ],
        "edits": [
            {
                "operation": "remove",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "requirement_ids": [named],
            }
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("unrelated_count", [False, True])
async def test_a_t2_counted_removal_never_passes_automatically(
    project_tmp: Path, unrelated_count: bool
) -> None:
    # Review F2: a T2 removal names how many go, not a total; this plan records no SAM
    # target, so the removal is unbound and has no M - k reading (decision 302c). An
    # unrelated matched COUNT item (apples) never attests it.
    store, final = await run(
        project_tmp,
        f"f2-t2-{unrelated_count}",
        counted_result(
            "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
        ),
        plan=removal_plan(named="q2", unrelated_count=unrelated_count),
        readings={},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_t1_counted_removal_keeps_its_ordinary_pass(project_tmp: Path) -> None:
    # T1 is verified by F1 against its own COUNT item inside the result gate; the
    # coordinator adds no final count for a removal of visible instances.
    store, final = await run(
        project_tmp,
        "f2-t1",
        counted_result(
            "j",
            text="2 cups",
            model_reading=CountReading("total", 2, None, "single", False, "cups"),
        ),
        plan=removal_plan(named="q1"),
        readings={"q1": CountReading("total", 2, None, "single", False, "cups")},
    )
    assert final.state is CorrectionJobState.COMPLETED
    assert disposition(store, final.job_id)["passed_automated_checks"] is True


REMOVE_ONE = "Remove one of the cups"
REMOVE_TWO = "Remove two of the cups"
V06 = {"prompt_revision": "OBSERVATION_VERIFY_V10"}
DIGEST = "0" * 64


def t2_plan(
    *,
    sam_text: str | None = "cups",
    selection_count: Any = 1,
    text: str = REMOVE_ONE,
    target_quotes: tuple[str, ...] = ("cups",),
) -> dict[str, Any]:
    """A test-only stored T2 plan: the REMOVE on a ``count`` region names the ATTRIBUTE q1.

    q1 is the fixture's frozen requirement, so its check carries the M - k reading; the
    region records the SAM target the removal is bound to (decision 302c).
    """

    plan = removal_plan(named="q1")
    plan["requirements"] = [
        {"id": "q3", "kind": "entity", "text": "cups", "depends_on": []},
        {"id": "q1", "kind": "attribute", "text": text, "depends_on": ["q3"]},
    ]
    region = plan["regions"][0]
    region["selection_count"] = selection_count
    region["target_quotes"] = list(target_quotes)
    if sam_text is not None:
        region["sam_text"] = sam_text
    return plan


def t2_evidence(
    candidates: int = 3,
    k: int = 1,
    *,
    requirement_id: str = "q1",
    region_id: str = "r1",
    key: str = "r1",
) -> dict[str, Any]:
    """Test-only stored T2 evidence: SAM found ``candidates`` cups and k of them go.

    The ``PluralCandidateApproval`` dump the selection stores (F-A4-1); the digests are
    placeholders, since F4 reads only the ids, the requirement and k.
    """

    ids = [f"c{n}" for n in range(1, candidates + 1)]
    selection = {
        "requirement_id": requirement_id,
        "selection_count": k,
        "selected_candidate_ids": sorted(ids[:k]),
        "selected_mask_sha256s": [DIGEST] * k,
        "union_mask_sha256": DIGEST,
        "request_sha256": DIGEST,
        "selection_evidence_sha256": DIGEST,
    }
    approval = {
        "region_id": region_id,
        "candidate_ids": ids,
        "sam_response_sha256": DIGEST,
        "approve_envelope": False,
        "count_selection": selection,
    }
    return {"plural_candidates": {key: approval}}


def removal_result(
    *,
    source: int | None = 3,
    observed: int | None = 2,
    provenance: dict[str, Any] | None = None,
    text: str = REMOVE_ONE,
    k: int = 1,
) -> CorrectionPipelineResult:
    reading = observe_count(
        text,
        CountBound.RELATIVE,
        k,
        observed,
        ("cups",),
        source,
        reading=CountReading("removed", k, None, "single", False, "cups"),
    )
    return counted_result(
        "j", count=reading, provenance=V06 if provenance is None else provenance, model_reading=None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "k", "stored", "observed"), [(REMOVE_ONE, 1, 3, 2), (REMOVE_TWO, 2, 5, 3)]
)
async def test_a_typed_t2_reading_of_the_stored_m_minus_k_attests(
    project_tmp: Path, text: str, k: int, stored: int, observed: int
) -> None:
    # F-A4-1: the verifier's SOURCE count equals the SAM M the selection stored.
    store, final = await run(
        project_tmp,
        f"f4-t2-pass-{k}",
        removal_result(source=stored, observed=observed, text=text, k=k),
        plan=t2_plan(selection_count=k, text=text),
        evidence=t2_evidence(stored, k),
        readings={"q1": CountReading("removed", k, None, "single", False, "cups")},
    )
    assert final.state is CorrectionJobState.COMPLETED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record["reason_codes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["mugs", "東京15"])
async def test_t2_uses_model_source_quote_instead_of_execution_label_spelling(
    project_tmp: Path, label: str
) -> None:
    _store, final = await run(
        project_tmp,
        "model-t2-label",
        removal_result(),
        plan=t2_plan(sam_text=label),
        evidence=t2_evidence(),
        readings={"q1": CountReading("removed", 1, None, "single", False, "cups")},
    )
    assert final.state is CorrectionJobState.COMPLETED


T2_DOUBTS = {
    # Only a call that asked the SOURCE count (V06/V07) carries a relative reading.
    "count_revision_without_source": lambda: (removal_result(provenance={}), t2_plan()),
    "candidate_is_not_m_minus_k": lambda: (removal_result(observed=3), t2_plan()),
    # M > k: the removal keeps at least one instance, as the T2 selection demands.
    "source_not_above_k": lambda: (removal_result(source=1, observed=0), t2_plan()),
    "untyped_source": lambda: (removal_result(source=None), t2_plan()),
    "k_differs_from_the_text": lambda: (removal_result(), t2_plan(selection_count=2)),
    "no_sam_target": lambda: (removal_result(), t2_plan(sam_text=None)),
    "another_model_target_quote": lambda: (
        removal_result(),
        t2_plan(sam_text="mugs", target_quotes=("mugs",)),
    ),
    # A record forged in memory: the application checks the stored model change (-1).
    "forged_change": lambda: (
        counted_result(
            "j",
            count=observe_count(
                REMOVE_ONE,
                CountBound.RELATIVE,
                1,
                2,
                ("cups",),
                3,
                reading=CountReading("removed", 1, None, "single", False, "cups"),
            ).model_copy(update={"change": -2}),
            provenance=V06,
            model_reading=None,
        ),
        t2_plan(),
    ),
    "total_form": lambda: (
        counted_result(
            "j",
            text=REMOVE_ONE,
            observed=2,
            entities=("cups",),
            provenance=V06,
            model_reading=CountReading("total", 2, None, "single", False, "cups"),
        ),
        t2_plan(),
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(T2_DOUBTS))
async def test_a_t2_reading_short_of_typed_m_minus_k_keeps_g17(
    project_tmp: Path, name: str
) -> None:
    # The stored M (3, k = 1) is the fixture's own, so only the named doubt refuses.
    result, plan = T2_DOUBTS[name]()
    store, final = await run(
        project_tmp,
        f"f4-t2-{name}",
        result,
        plan=plan,
        evidence=t2_evidence(),
        readings={"q1": CountReading("removed", 1, None, "single", False, "cups")},
    )
    assert_g17(store, final)


def _with_approval_field(field: str, value: Any) -> dict[str, Any]:
    evidence = t2_evidence()
    approval = evidence["plural_candidates"]["r1"]
    if value is None:
        del approval[field]
    else:
        approval[field] = value
    return evidence


STORED_DOUBTS = {
    # Review F-A4-1: SAM stored 5 cups and the editor removed two; the verifier misreads
    # the SOURCE as 4 and counts the 3 left, so 4 - 1 == 3 holds and only M refuses it.
    "claude_review_source_misread": lambda: (removal_result(source=4, observed=3), t2_evidence(5)),
    # Review F-A4-REV-01: 4 stored cups; the verifier reads 3 and the 2 left.
    "gemini_review_source_misread": lambda: (removal_result(source=3, observed=2), t2_evidence(4)),
    "stored_below_the_reading": lambda: (removal_result(), t2_evidence(2)),
    "no_evidence": lambda: (removal_result(), None),
    "evidence_not_an_object": lambda: (removal_result(), ["r1"]),
    "no_plural_candidates": lambda: (removal_result(), {"plural_candidates": None}),
    "another_region": lambda: (removal_result(), t2_evidence(region_id="r2", key="r2")),
    "region_id_differs_from_its_key": lambda: (removal_result(), t2_evidence(region_id="r2")),
    "another_requirement": lambda: (removal_result(), t2_evidence(requirement_id="q2")),
    "another_k": lambda: (removal_result(), t2_evidence(k=2)),
    "no_count_selection": lambda: (removal_result(), _with_approval_field("count_selection", None)),
    "unknown_field": lambda: (removal_result(), _with_approval_field("visible_count", 3)),
    "duplicate_candidates": lambda: (
        removal_result(),
        _with_approval_field("candidate_ids", ["c1", "c2", "c2"]),
    ),
    "candidate_ids_not_a_list": lambda: (
        removal_result(),
        _with_approval_field("candidate_ids", 3),
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STORED_DOUBTS))
async def test_a_t2_reading_without_the_same_stored_m_keeps_g17(
    project_tmp: Path, name: str
) -> None:
    # F-A4-1: a typed M - k of the verifier's own M is unverifiable unless the selection
    # stored the same M for the same requirement, region and k.
    result, evidence = STORED_DOUBTS[name]()
    store, final = await run(
        project_tmp,
        f"f4-t2s-{name}",
        result,
        plan=t2_plan(),
        evidence=evidence,
        readings={"q1": CountReading("removed", 1, None, "single", False, "cups")},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("observed", "revision"),
    [(5, "OBSERVATION_VERIFY_V10"), (4, "OBSERVATION_VERIFY_V10"), (5, "OBSERVATION_VERIFY_V08")],
)
async def test_a_relative_count_never_attests(
    project_tmp: Path, observed: int, revision: str
) -> None:
    # F-A4-1 (PM decision pending user review): "add two more apples" has no stored SOURCE
    # count bound to its ids, so even M = 3 with 5 in CANDIDATE keeps G17. Stored T2
    # evidence of the same id never stands in for one.
    text = "add two more apples"
    reading = observe_count(
        text,
        CountBound.RELATIVE,
        2,
        observed,
        ("apples",),
        3,
        reading=CountReading("added", 2, None, "single", False, "apples"),
    )
    result = counted_result(
        "j", count=reading, provenance={"prompt_revision": revision}, model_reading=None
    )
    store, final = await run(
        project_tmp,
        f"f4-rel-{observed}-{revision}",
        result,
        plan=count_plan(text=text),
        evidence=t2_evidence(3, 2),
        readings={"q1": CountReading("added", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_an_exact_record_never_attests_a_relative_count(project_tmp: Path) -> None:
    forged = observe_count(
        "5 apples",
        CountBound.EXACT,
        5,
        5,
        ("apples",),
        reading=CountReading("total", 5, None, "single", False, "apples"),
    )
    assert forged.typed
    result = counted_result("j", count=forged, provenance=V06, model_reading=None)
    store, final = await run(
        project_tmp,
        "f4-rel-exact",
        result,
        plan=count_plan(text="add two more apples"),
        readings={"q1": CountReading("added", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


@pytest.mark.parametrize("damage", ["none", "kind_missing", "unknown_requirement"])
def test_an_unreadable_removal_plan_needs_the_final_count(damage: str) -> None:
    # The T1 plan needs no final count; structural doubt in the removal check answers True.
    from image_correction.reviewed_placement import authorization_requires_final_count

    plan = removal_plan(named="q1")
    if damage == "kind_missing":
        del plan["requirements"][-1]["kind"]
    elif damage == "unknown_requirement":
        plan["edits"][0]["requirement_ids"] = ["q9"]
    expected = damage != "none"
    assert authorization_requires_final_count(payload_for(plan, readings={})(SERVICE)) is expected


def test_the_status_of_the_counted_check_is_satisfied() -> None:
    # Guards the positive fixture: the passing case is a real SATISFIED, typed match.
    visual = counted_result(
        "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
    ).visual_report
    assert visual is not None
    (check,) = [item for item in visual.payload.checks if item.requirement_id == "q1"]
    assert check.status is RequirementStatus.SATISFIED
    assert check.count is not None and check.count.typed


@pytest.mark.parametrize("value", ["always", "", "COUNT_VERIFIED", True])
def test_the_coordinator_refuses_an_unknown_count_pass_policy(value: Any) -> None:
    with pytest.raises(ValueError, match="automatic count pass policy is invalid"):
        automatic_settings(SERVICE, automatic_count_pass=value)


def _dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


@pytest.mark.parametrize("path", AUTOMATIC_PROFILES)
def test_committed_profiles_declare_an_unqualified_vlm_route(path: str) -> None:
    # R-256 migration: the committed profiles keep the Qwen route, qualify_only (no bound
    # report), both enforcement keys qualified_route and method B with the SAM counter.
    resolved = load_runtime_settings(path, ROOT)
    block = resolved.settings.count_verification
    assert block is not None
    assert (block.route, block.use) == ("vlm", "qualify_only")
    assert block.qualification is not None and block.qualification.report_path is None
    assert block.enforcement.model_dump() == {
        "generation": "qualified_route",
        "editor_placed_add": "qualified_route",
    }
    assert block.relative_count.model_dump(exclude_none=True) == {
        "method": "cross_check",
        "source_counter": "sam",
    }
    chosen = candidate_settings_from_runtime(resolved)
    assert (chosen.automatic_count_pass, chosen.count_qualification) == (None, None)
    assert (chosen.count_route, chosen.editor_placed_count) == ("vlm", "qualified_route")


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        (
            {"route": "none", "use": None, "qualification": None, "sam": None,
             "local_vlm": None, "relative_count": {"method": "unverified"}},
            ("none", "qualified_route", "unverified"),
        ),
        (
            {"enforcement": {"generation": "qualified_route",
                             "editor_placed_add": "verifier_status"}},
            ("vlm", "verifier_status", "sam_cross_check"),
        ),
        (
            {"relative_count": {"method": "unverified"}, "sam": None, "local_vlm": None},
            ("vlm", "qualified_route", "unverified"),
        ),
    ],
)  # fmt: skip
def test_a_count_route_override_reaches_the_coordinator(
    block: dict[str, Any], expected: tuple[str, str, str]
) -> None:
    # Non-default overrides (section 5): route none, relaxed editor-placed enforcement and
    # method A each reach the coordinator settings; none of them attests.
    from count_qualification_doubles import with_block

    loaded = load_runtime_settings("configs/dev.yaml", ROOT)
    resolved = replace(loaded, settings=with_block(loaded.settings, **block))
    chosen = candidate_settings_from_runtime(resolved)
    assert (chosen.count_route, chosen.editor_placed_count, chosen.relative_count_method) == (
        expected
    )
    assert (chosen.automatic_count_pass, chosen.count_qualification) == (None, None)


def test_a_count_verified_override_reaches_the_coordinator_with_its_bound_report(
    project_tmp: Path,
) -> None:
    # R-073: count_verified needs a bound, passing report; test_count_qualification covers
    # the refusals. The report comes from a run with a labelled double verifier.
    settings = bound_settings(load_runtime_settings("configs/dev.yaml", ROOT).settings, project_tmp)
    resolved = resolve_runtime_settings(settings, project_tmp)
    chosen = candidate_settings_from_runtime(resolved)
    assert chosen.automatic_count_pass == "count_verified"
    assert chosen.count_route == "vlm"
    assert chosen.count_qualification is not None
    assert chosen.count_qualification.provider_id == settings.verification.provider_id
    payload = _dev_payload()
    payload["count_verification"]["use"] = "attest"
    with pytest.raises(ValueError, match="use attest requires the qualification report"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", ["automatic_count_pass", "relative_count_method"])
@pytest.mark.parametrize("mode", ["automatic", "always_review"])
def test_a_moved_review_count_key_is_refused_by_name(key: str, mode: str) -> None:
    # R-256 migration: an old profile fails at load naming the new block; no key is
    # silently ignored or remapped (count_verifier_qualification: test_count_routes).
    payload = copy.deepcopy(_dev_payload())
    review = payload["correction"]["review"]
    review["mode"] = mode
    review[key] = "count_verified" if key == "automatic_count_pass" else "sam_cross_check"
    with pytest.raises(ValueError, match=rf"correction\.review {key} moved to the top-level"):
        RuntimeSettings.model_validate(payload)
