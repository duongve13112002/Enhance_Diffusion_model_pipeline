"""Decisions 929 and 930: the count-conditional n and the verified count repair (R-249, R-261).

Labelled doubles only: ``ScriptedStages`` makes tiny synthetic PNGs, the verifier transport is
scripted, the corrector is ``StubCorrector`` and the qualified count route is the labelled
``_generation_route`` double of ``test_count_routes``. Multi-row policy tests explicitly double
measurement eligibility after checking refusal. Nothing here is live inference.
"""

from __future__ import annotations

import asyncio
import copy
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.generation_acceptance as acceptance
import image_correction.generation_pipeline as pipeline_module
from image_correction.audit_plan import ObservationType, RequirementKind, RequirementStatus
from image_correction.change_kinds import ChangeKind
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.config import (
    GenerationCorrectionSettings,
    GenerationCountRepairSettings,
    RequirementPlannerSettings,
)
from image_correction.generation_acceptance import (
    GenerationCountGate,
    count_linked_negatives,
    count_repair_counts,
    has_count_requirement,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import GenerationSubmission, PlanOutcome
from image_correction.generation_registry import ProductCountSettings
from image_correction.generation_resume import PLAN_UNAVAILABLE
from image_correction.language_fields import CountReading
from image_correction.observation_audit import (
    COUNT_REPAIR_EDIT_REVISION,
    OBSERVATION_AUDIT_REVISION,
    CountRepairFact,
    ObservationAuditError,
    ObservationVerdict,
    apply_count_repair,
    check_count_repair_facts,
    render_edit_prompt,
    render_observation_prompt,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import generation_correction_payload
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.unit.generation_acceptance_doubles import (
    DIFFERENT,
    JOB_ID,
    MISSING,
    NEGATIVE_SATISFIED,
    NEGATIVE_VIOLATED,
    UNCLEAR,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    real_verifier,
)
from tests.unit.generation_pipeline_doubles import ROOT, ScriptedStages, make_service
from tests.unit.generation_pipeline_doubles import pipeline_settings as base_settings
from tests.unit.test_count_routes import _generation_route
from tests.unit.test_generation_correction_stage import StubCorrector, run_job
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_observation_audit import policy
from tests.unit.test_r3_e2e_generation_driver import drv

State = GenerationJobState


def no_count_ledger() -> tuple[str, Any]:
    """A trusted ledger with no COUNT row (the planner reply is scripted as these items)."""

    items = (("entity", "horses"), ("attribute", "horses with black fur"))
    return count_ledger("Brown horses with black fur.", items, readings=None, tags=("en",))


def source_entry() -> ImageManifestEntry:
    return ImageManifestEntry(
        label="SOURCE", image_id="source-1", sha256="a" * 64, width=8, height=8
    )


def settings_with(default: int, when: int, **updates: Any) -> Any:
    n = ProductCountSettings.model_validate({"default": default, "when_count_requirement": when})
    return base_settings(n=n, **updates)


def with_count_plan(stages: ScriptedStages, *, counted: bool = True) -> ScriptedStages:
    if counted:
        prompt, ledger = count_ledger(readings=None, tags=("en",))
    else:
        prompt, ledger = no_count_ledger()
    # The submitted prompt is the ledger's own original prompt (acceptance binds the two).
    stages.plan_text = prompt
    stages.plan_override = PlanOutcome(ledger, None, "qwen", "qwen-planner")
    return stages


def generated(stages: ScriptedStages) -> int:
    return sum(call.n for call, _prompt, _refs in stages.calls.get("generate_args", []))


async def run_n(tmp_path: Path, settings: Any, *, n: int | None, counted: bool) -> tuple[Any, Any]:
    stages = with_count_plan(ScriptedStages(settings), counted=counted)
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await run_job(service, prompt=stages.plan_text, n=n)
    await service.aclose()
    return job, stages


# --- decision 929: effective n after the trusted ledger ------------------------------------


@pytest.mark.asyncio
async def test_an_unset_n_on_a_count_ledger_takes_when_count_requirement(tmp_path: Path) -> None:
    job, stages = await run_n(tmp_path, settings_with(1, 3), n=None, counted=True)
    assert generated(stages) == 3
    assert job.record["candidate_count"] == {"n": 3, "reason": "count_requirement"}
    assert job.record["generation"]["requested"] == 3


@pytest.mark.asyncio
async def test_a_ledger_without_a_count_row_keeps_the_default(tmp_path: Path) -> None:
    job, stages = await run_n(tmp_path, settings_with(1, 3), n=None, counted=False)
    assert generated(stages) == 1
    assert job.record["candidate_count"] == {"n": 1, "reason": "profile_default"}


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [1, 2])
async def test_an_explicit_n_is_never_raised(tmp_path: Path, explicit: int) -> None:
    job, stages = await run_n(tmp_path, settings_with(1, 3), n=explicit, counted=True)
    assert generated(stages) == explicit
    assert job.record["candidate_count"] == {"n": explicit, "reason": "explicit_n"}


def test_has_count_requirement_reads_the_ledgers_typed_rows() -> None:
    assert has_count_requirement(count_ledger(readings=None, tags=("en",))[1])
    assert not has_count_requirement(no_count_ledger()[1])


@pytest.mark.asyncio
async def test_a_resumed_job_replays_its_stored_n(tmp_path: Path) -> None:
    settings = settings_with(1, 3)
    first = with_count_plan(ScriptedStages(settings))
    submission = GenerationSubmission(prompt=first.plan_text, n=None, seed=0)
    crashed = await crash(
        tmp_path, at="generate2", settings=settings, stages=first, submission=submission
    )
    assert job_of(crashed).record["candidate_count"] == {"n": 3, "reason": "count_requirement"}
    service, _second, _ = await restart(crashed, tmp_path)
    final = job_of(crashed)
    assert final.record["candidate_count"] == {"n": 3, "reason": "count_requirement"}
    assert final.record["generation"]["requested"] == 3
    assert final.record["generation"]["produced"] == 3
    await service.aclose()


@pytest.mark.asyncio
async def test_a_resume_that_would_choose_another_n_is_refused(tmp_path: Path) -> None:
    settings = settings_with(1, 3)
    first = with_count_plan(ScriptedStages(settings))
    submission = GenerationSubmission(prompt=first.plan_text, n=None, seed=0)
    crashed = await crash(
        tmp_path, at="generate2", settings=settings, stages=first, submission=submission
    )
    # The profile changed under the job (labelled: the config digest is held fixed on purpose).
    changed = replace(crashed, settings=settings_with(1, 2))
    service, second, recovered = await restart(changed, tmp_path)
    assert recovered == ((crashed.job_id, State.FAILED, PLAN_UNAVAILABLE),)
    assert second.names() == []
    await service.aclose()


# --- configuration: override and refusal per key -------------------------------------------


def _dev() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text("utf-8"))
    # Decision 1011: a planner block validated alone names its one provider (a profile compiles it).
    raw["requirement_planner"]["planner_provider_id"] = "local"
    return raw


def test_count_repair_override_takes_effect_and_every_key_is_required() -> None:
    values = generation_correction_payload(
        mode="after_generation",
        provider_profile_id="profile-1",
        max_edit_rounds=2,
        count_repair={"enabled": True, "max_rounds": 2, "trigger": "count_any"},
    )
    loaded = GenerationCorrectionSettings.model_validate(values)
    assert loaded.count_repair == GenerationCountRepairSettings(
        enabled=True, max_rounds=2, trigger="count_any"
    )
    for key in ("enabled", "max_rounds", "trigger"):
        missing = copy.deepcopy(values)
        del missing["count_repair"][key]
        with pytest.raises(ValidationError):
            GenerationCorrectionSettings.model_validate(missing)
    without = copy.deepcopy(values)
    del without["count_repair"]
    with pytest.raises(ValidationError):
        GenerationCorrectionSettings.model_validate(without)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"enabled": 1}, "count_repair"),
        ({"max_rounds": 0}, "max_rounds"),
        ({"max_rounds": True}, "max_rounds"),
        ({"max_rounds": 3}, "exceeds max_edit_rounds"),
        ({"trigger": "count"}, "trigger"),
        ({"extra": True}, "extra"),
    ],
)
def test_an_invalid_count_repair_is_refused(changes: dict[str, Any], message: str) -> None:
    values = generation_correction_payload(
        mode="after_generation",
        provider_profile_id="profile-1",
        max_edit_rounds=2,
        count_repair={"enabled": True, "max_rounds": 1, "trigger": "count_only"} | changes,
    )
    with pytest.raises(ValidationError, match=message):
        GenerationCorrectionSettings.model_validate(values)


def test_an_enabled_count_repair_needs_the_correction_stage() -> None:
    values = generation_correction_payload(
        count_repair={"enabled": True, "max_rounds": 1, "trigger": "count_only"}
    )
    with pytest.raises(ValidationError, match="needs mode after_generation"):
        GenerationCorrectionSettings.model_validate(values)


def test_audit_not_applicable_kinds_override_takes_effect_and_is_required() -> None:
    raw = _dev()["requirement_planner"]
    assert tuple(raw["audit_not_applicable_kinds"]) == COMMITTED_AUDIT_NA_KINDS
    raw["audit_not_applicable_kinds"] = ["global"]
    assert RequirementPlannerSettings.model_validate(raw).audit_not_applicable_kinds == ("global",)
    raw["audit_not_applicable_kinds"] = []
    assert RequirementPlannerSettings.model_validate(raw).audit_not_applicable_kinds == ()
    del raw["audit_not_applicable_kinds"]
    with pytest.raises(ValidationError):
        RequirementPlannerSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("kinds", "message"),
    [
        (["entity"], "cannot list entity, count, relation or negative"),
        (["count"], "cannot list entity, count, relation or negative"),
        (["relation", "global"], "cannot list entity, count, relation or negative"),
        (["negative"], "cannot list entity, count, relation or negative"),
        (["global", "global"], "unique requirement kinds"),
        (["colour"], "unique requirement kinds"),
        (["Global"], "unique requirement kinds"),
        ("global", "audit_not_applicable_kinds"),
        (None, "audit_not_applicable_kinds"),
    ],
)
def test_an_invalid_audit_not_applicable_kinds_is_refused(kinds: Any, message: str) -> None:
    raw = _dev()["requirement_planner"]
    raw["audit_not_applicable_kinds"] = kinds
    with pytest.raises(ValidationError, match=message):
        RequirementPlannerSettings.model_validate(raw)


# --- decision 930: the count-repair trigger matrix -----------------------------------------


def _count_key(ledger: Any) -> tuple[str, str]:
    (pair,) = (
        (f"r{index}", item.id)
        for index, item in enumerate(ledger.requirements)
        if item.kind is RequirementKind.COUNT
    )
    return pair


HORSES = CountReading("total", 2, None, "single", False, "horses", scope="main_subject")


def _judge_rows(
    prompt: str,
    ledger: Any,
    counted: int,
    *,
    extra_rows: dict[str, str] | None = None,
    entity_status: str | None = None,
    attesting: bool = True,
) -> Any:
    """Script the scoped verifier wire response and qualify English subject totals 1..9."""

    candidate = generation_candidate()
    request = acceptance.build_generation_verification_request(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="claude",
        planner_model_id="planner-double",
        allow_cloud=True,
        scoped_counts=True,
    )
    # The scoped pair is sent entity first regardless of the ledger's internal ID order.
    (key,) = (
        f"r{i}" for i, row in enumerate(request.requirements) if row.kind is RequirementKind.COUNT
    )
    statuses = extra_rows
    if entity_status is not None:
        assert len(request.requirements) == 2
        assert request.requirements[0].kind is RequirementKind.ENTITY
        statuses = {"r0": entity_status}
    transport = ScriptedTransport(statuses, counts={key: {"counted": counted}})
    verifier = real_verifier(
        transport,
        verifier_provider_id="claude",
        verifier_model_id="reader-double",
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
    )
    report = asyncio.run(verifier.verify_generation_live(request))
    route = None
    if attesting:
        route = _generation_route(
            report,
            route_kind="claude",
            cells=frozenset(("main_subject", frozenset({"en"}), total) for total in range(1, 10)),
        )
    gate = GenerationCountGate(
        "qualified_route",
        "claude",
        route,
        primary_claude_arm=True,
        attesting_providers=("claude",),
        scoped_counts=True,
    )

    def judge() -> Any:
        return acceptance.judge_candidate(
            job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=gate
        )

    verdict = judge()
    if extra_rows is None:
        return verdict

    # The measured reader cannot attest a ledger with extra rows. Exercise the downstream
    # trigger and linking rules for a hypothetical wider measurement only after proving refusal.
    assert len(request.requirements) > 2
    assert verdict.count_wrong == () and verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_any") == ()
    # Present only the measured pair inside the scope check. Report binding, linking and
    # trigger selection still see the full ledger, and the real check still requires a route.
    counted_row = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    ids = {counted_row.id, *counted_row.depends_on}
    rows = (row for row in acceptance._ledger_rows(ledger) if row[0] in ids)
    pair = tuple(sorted(rows, key=lambda row: row[1] is RequirementKind.COUNT))
    real_scope = acceptance._count_attestation_scope

    def pair_only(*args: Any) -> Any:
        with patch.object(acceptance, "_ledger_rows", return_value=pair):
            return real_scope(*args)

    with patch.object(acceptance, "_count_attestation_scope", pair_only):
        return judge()


def _judged(*, counted: int, attesting: bool = True, entity_status: str | None = None) -> Any:
    prompt, ledger = count_ledger(
        "Two horses.",
        (("entity", "horses"), ("count", "Two horses")),
        readings={1: HORSES},
        tags=("en",),
    )
    verdict = _judge_rows(prompt, ledger, counted, entity_status=entity_status, attesting=attesting)
    return verdict, ledger


@pytest.mark.parametrize("counted", [1, 3, 5])
def test_an_attested_wrong_count_starts_the_repair_with_typed_numbers(counted: int) -> None:
    verdict, ledger = _judged(counted=counted)
    _, requirement_id = _count_key(ledger)
    assert not verdict.passed
    assert verdict.count_wrong == ((requirement_id, counted, 2),)
    for trigger in ("count_only", "count_any"):
        assert count_repair_counts(verdict, trigger) == ((requirement_id, counted, 2),)


def test_an_unattested_count_never_starts_a_repair_and_never_passes() -> None:
    verdict, _ = _judged(counted=3, attesting=False)
    assert not verdict.passed and verdict.count_wrong == ()
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any") == ()


def test_a_wrong_count_outside_the_qualification_starts_no_repair_and_never_passes() -> None:
    # The route double qualifies totals 1..9: a reading of 10 is not attested, so no repair.
    verdict, _ = _judged(counted=10)
    assert not verdict.passed and verdict.count_wrong == ()
    assert count_repair_counts(verdict, "count_any") == ()


def test_count_repair_refuses_a_wrong_count_from_an_untrusted_or_unlisted_report() -> None:
    # Defence in depth: even a verdict that carries count_wrong starts no repair unless its
    # report comes from a trusted verifier that verification.attesting_providers lists.
    from image_correction.generation_acceptance import GenerationAcceptanceError

    verdict, _ = _judged(counted=3)
    assert count_repair_counts(verdict, "count_any")
    report = verdict.verification
    # A same-provider verifier is not trusted under the "provider" independence scope.
    assert report.provenance.relation == "same_provider_different_model"
    provenance = report.provenance.model_copy(update={"independence_scope": "provider"})
    untrusted = report.model_copy(update={"provenance": provenance})
    assert not untrusted.provenance.is_trusted_verifier
    for changed in (
        replace(verdict, verification=untrusted),
        replace(verdict, verifier_listed=False),
    ):
        assert changed.count_wrong == verdict.count_wrong
        for trigger in ("count_only", "count_any"):
            assert count_repair_counts(changed, trigger) == ()
    # A wrong count with no report at all is refused when the verdict is built.
    with pytest.raises(GenerationAcceptanceError, match="verdict_count_wrong_invalid"):
        replace(verdict, verification=None)


def test_a_right_count_starts_no_repair() -> None:
    verdict, _ = _judged(counted=2)
    assert verdict.passed and verdict.count_unattested == 0
    assert verdict.count_wrong == () and count_repair_counts(verdict, "count_any") == ()


def test_a_missing_entity_blocks_count_only_but_allows_count_any_on_the_qualified_pair() -> None:
    verdict, ledger = _judged(counted=3, entity_status=MISSING)
    _, requirement_id = _count_key(ledger)
    assert verdict.violated_count == 2
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any") == ((requirement_id, 3, 2),)


def test_another_miss_blocks_count_only_but_rides_along_with_count_any() -> None:
    prompt, ledger = count_ledger(readings={1: HORSES}, tags=("en",))
    other = next(
        f"r{index}"
        for index, item in enumerate(ledger.requirements)
        if item.kind is RequirementKind.ATTRIBUTE
    )
    verdict = _judge_rows(prompt, ledger, counted=3, extra_rows={other: MISSING})
    _, requirement_id = _count_key(ledger)
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any") == ((requirement_id, 3, 2),)


def test_an_unknown_trigger_is_refused() -> None:
    verdict, _ = _judged(counted=3)
    with pytest.raises(ValueError, match="trigger"):
        count_repair_counts(verdict, "always")  # type: ignore[arg-type]


# --- the "no more, no fewer" negative row linked to the measured COUNT row (R-261) ---------

NO_FEWER_ITEMS = (("entity", "horses"), ("entity", "barn"), ("count", "Two horses"))
NO_FEWER_PROMPT = "Two horses in a barn, no more and no fewer."
FORBIDDEN_ID = "req_no_fewer_row"


def _no_fewer(**negative: Any) -> tuple[str, Any, str, str, str]:
    """A fielded ledger with a predicate-negative row appended to the planner-bound rows.

    Labelled double: the planner payload of the shared builder cannot carry a typed negative
    binding, so the row is a copy of the COUNT row with the binding set directly; ``negative``
    overrides any of those fields.
    """

    prompt, ledger = count_ledger(
        NO_FEWER_PROMPT, NO_FEWER_ITEMS, readings={2: HORSES}, tags=("en",)
    )
    # The ledger orders its rows by id, so each is found by kind and planner excerpt.
    by_text = {item.text: item.id for item in ledger.requirements}
    horses, barn, counted = by_text["horses"], by_text["barn"], by_text["Two horses"]
    row = next(item for item in ledger.requirements if item.id == counted)
    binding: dict[str, Any] = {
        "id": FORBIDDEN_ID,
        "kind": RequirementKind.NEGATIVE,
        "text": "no more and no fewer",
        "negative_target": "predicate",
        "change_kind": ChangeKind.COUNT,
        "depends_on": (horses,),
    }
    forbidden = row.model_copy(update=binding | negative)
    ledger = ledger.model_copy(update={"requirements": (*ledger.requirements, forbidden)})
    return prompt, ledger, counted, FORBIDDEN_ID, barn


def _judged_no_fewer(
    *,
    counted: int = 3,
    negative_status: str = NEGATIVE_VIOLATED,
    attesting: bool = True,
    other: dict[str, str] | None = None,
    **negative: Any,
) -> tuple[Any, Any, str, str]:
    prompt, ledger, counted_id, forbidden_id, _ = _no_fewer(**negative)
    keys = {item.id: f"r{index}" for index, item in enumerate(ledger.requirements)}
    statuses = {keys[forbidden_id]: negative_status} | (other or {})
    verdict = _judge_rows(prompt, ledger, counted, extra_rows=statuses, attesting=attesting)
    return verdict, ledger, counted_id, forbidden_id


@pytest.mark.parametrize("counted", [1, 3])
def test_a_violated_no_more_no_fewer_row_is_measured_by_its_attested_count_row(
    counted: int,
) -> None:
    verdict, _, counted_id, forbidden_id = _judged_no_fewer(counted=counted)
    assert not verdict.passed and verdict.violated_count == 2
    assert verdict.count_wrong == ((counted_id, counted, 2),)
    assert verdict.count_linked_ids == (forbidden_id,)
    expected = ((counted_id, counted, 2),)
    assert count_repair_counts(verdict, "count_only") == expected
    assert count_repair_counts(verdict, "count_any") == expected


def test_without_an_attesting_route_the_linked_negative_starts_nothing_and_never_passes() -> None:
    # Documents the limit: ``qualify_only`` builds no route, so no total is attested at all.
    verdict, _, _, _ = _judged_no_fewer(attesting=False)
    assert not verdict.passed and verdict.count_wrong == () and verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any") == ()


def test_a_satisfied_negative_needs_no_link_and_a_right_count_links_nothing() -> None:
    verdict, _, counted_id, _ = _judged_no_fewer(negative_status=NEGATIVE_SATISFIED)
    assert verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_only") == ((counted_id, 3, 2),)
    right, _, _, _ = _judged_no_fewer(counted=2)
    assert right.count_wrong == () and right.count_linked_ids == ()
    assert count_repair_counts(right, "count_any") == ()


@pytest.mark.parametrize(
    "negative",
    [
        {"negative_target": "text"},
        {"negative_target": None},
        {"change_kind": ChangeKind.ATTRIBUTE},
        {"change_kind": None},
        {"depends_on": ()},
    ],
    ids=["text_target", "untyped_target", "other_change_kind", "untyped_change", "no_entity"],
)
def test_a_negative_that_is_not_a_typed_count_predicate_stays_unlinked(
    negative: dict[str, Any],
) -> None:
    verdict, _, _, forbidden_id = _judged_no_fewer(**negative)
    assert forbidden_id not in verdict.count_linked_ids
    assert verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any")


def test_a_negative_about_another_entity_stays_unlinked() -> None:
    _, _, _, _, barn = _no_fewer()
    verdict, _, _, _ = _judged_no_fewer(depends_on=(barn,))
    assert verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_only") == ()


def test_a_negative_that_also_bounds_an_uncounted_entity_stays_unlinked() -> None:
    # The row names the counted horses and the barn nobody counts: only part of it is measured.
    _, ledger, counted_id, _, barn = _no_fewer()
    (horses,) = next(item for item in ledger.requirements if item.id == counted_id).depends_on
    verdict, _, _, _ = _judged_no_fewer(depends_on=(horses, barn))
    assert verdict.count_linked_ids == ()
    assert count_repair_counts(verdict, "count_only") == ()
    linked, _, _, forbidden_id = _judged_no_fewer(depends_on=(horses,))
    assert linked.count_linked_ids == (forbidden_id,)


def test_a_linked_negative_never_hides_another_unsatisfied_row() -> None:
    _, ledger, _, _, barn = _no_fewer()
    barn_key = next(f"r{i}" for i, item in enumerate(ledger.requirements) if item.id == barn)
    verdict, _, counted_id, _ = _judged_no_fewer(other={barn_key: MISSING})
    assert verdict.count_linked_ids and verdict.violated_count == 3
    assert count_repair_counts(verdict, "count_only") == ()
    assert count_repair_counts(verdict, "count_any") == ((counted_id, 3, 2),)
    unverifiable, _, _, _ = _judged_no_fewer(other={barn_key: UNCLEAR})
    assert unverifiable.unverifiable_count == 1
    assert count_repair_counts(unverifiable, "count_only") == ()


def test_the_link_needs_a_trusted_listed_report_like_the_count_itself() -> None:
    verdict, _, _, _ = _judged_no_fewer()
    assert count_repair_counts(verdict, "count_only")
    assert count_repair_counts(replace(verdict, verifier_listed=False), "count_only") == ()


def test_a_verdict_refuses_linked_rows_without_a_measured_count() -> None:
    from image_correction.generation_acceptance import GenerationAcceptanceError

    verdict, _, _, forbidden_id = _judged_no_fewer()
    for changed in (
        {"count_wrong": (), "count_linked_ids": (forbidden_id,)},
        {"count_linked_ids": (forbidden_id, forbidden_id)},
        {"count_linked_ids": ("a", "b", "c")},
        {"count_linked_ids": [forbidden_id]},
    ):
        with pytest.raises(GenerationAcceptanceError, match="verdict_count"):
            replace(verdict, **changed)


def _row(
    identifier: str,
    kind: RequirementKind,
    *,
    depends_on: tuple[str, ...] = (),
    target: str | None = None,
    change: ChangeKind | None = None,
) -> Any:
    return SimpleNamespace(
        id=identifier, kind=kind, depends_on=depends_on, negative_target=target, change_kind=change
    )


_IDS = st.sampled_from([f"e{index}" for index in range(4)])


@st.composite
def _ledgers(draw: Any) -> tuple[Any, set[str], set[str]]:
    rows: list[Any] = []
    for index in range(draw(st.integers(0, 6))):
        kind = draw(
            st.sampled_from(
                [RequirementKind.COUNT, RequirementKind.NEGATIVE, RequirementKind.ENTITY]
            )
        )
        rows.append(
            _row(
                f"r{index}",
                kind,
                depends_on=tuple(draw(st.lists(_IDS, max_size=3, unique=True))),
                target=draw(st.sampled_from(["predicate", "text", "none", None, "e0"])),
                change=draw(st.sampled_from([ChangeKind.COUNT, ChangeKind.ATTRIBUTE, None])),
            )
        )
    ids = [row.id for row in rows]
    pick = st.sets(st.sampled_from(ids), max_size=len(ids)) if ids else st.just(set())
    return SimpleNamespace(requirements=tuple(rows)), draw(pick), draw(pick)


@given(_ledgers())
def test_linking_depends_only_on_typed_bindings_and_never_widens(
    case: tuple[Any, set[str], set[str]],
) -> None:
    ledger, measured, violated = case
    linked = set(count_linked_negatives(ledger, measured, violated))
    rows = {row.id: row for row in ledger.requirements}
    counted = {
        entity
        for row in ledger.requirements
        if row.kind is RequirementKind.COUNT and row.id in measured
        for entity in row.depends_on
    }
    for identifier in linked:
        row = rows[identifier]
        assert row.kind is RequirementKind.NEGATIVE and row.negative_target == "predicate"
        assert row.change_kind is ChangeKind.COUNT and identifier in violated
        assert identifier not in measured and row.depends_on
        assert set(row.depends_on) <= counted
    # Monotone: fewer measured count rows or fewer violated rows never link more.
    for smaller in (set(sorted(measured)[:-1]), set()):
        assert set(count_linked_negatives(ledger, smaller, violated)) <= linked
    assert set(count_linked_negatives(ledger, measured, set(sorted(violated)[:-1]))) <= linked
    # Nothing is measured: nothing links.
    assert count_linked_negatives(ledger, set(), violated) == ()


def _repair_settings(*, correct_when: str = "not_passed", **repair: Any) -> Any:
    values = generation_correction_payload(
        mode="after_generation",
        correct_when=correct_when,
        provider_profile_id="profile-1",
        count_repair={"enabled": True, "max_rounds": 1, "trigger": "count_only"} | repair,
    )
    return base_settings(correction=GenerationCorrectionSettings.model_validate(values))


async def _corrected_job(
    tmp_path: Path, settings: Any, monkeypatch: pytest.MonkeyPatch, counts: Any
) -> tuple[Any, StubCorrector, str]:
    _, ledger = count_ledger(readings=None, tags=("en",))
    key, requirement_id = _count_key(ledger)
    stages = with_count_plan(
        ScriptedStages(settings, transport=ScriptedTransport({key: DIFFERENT}))
    )
    seen: list[str] = []

    def scripted(verdict: Any, trigger: str) -> Any:
        # Labelled double of the attested route: the matrix above covers the real function.
        seen.append(trigger)
        return tuple((requirement_id, *pair) for pair in counts)

    monkeypatch.setattr(pipeline_module, "count_repair_counts", scripted)
    corrector = StubCorrector(state="not_completed")
    service, _, _ = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    job = await run_job(service, prompt=stages.plan_text, n=1)
    await service.aclose()
    assert seen == [settings.correction.count_repair.trigger]
    return job, corrector, requirement_id


@pytest.mark.asyncio
async def test_a_verified_wrong_count_hands_typed_counts_to_the_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, corrector, requirement_id = await _corrected_job(
        tmp_path, _repair_settings(), monkeypatch, [(3, 2)]
    )
    (handoff,) = corrector.calls
    assert handoff.count_repair == (CountRepairFact(requirement_id, 3, 2),)
    assert job.record["correction"]["count_repair"] == {
        "trigger": "count_only",
        "triggered": True,
        "max_rounds": 1,
        "counts": [{"requirement_id": requirement_id, "observed_count": 3, "required_count": 2}],
    }
    # Re-verification decides: a correction that did not pass never completes the job.
    assert job.state is not State.COMPLETED and job.record["result"]["passed"] is False


@pytest.mark.asyncio
async def test_no_attested_count_keeps_the_generic_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The scripted verifier leaves every row unverifiable (no violated row), which the default
    # ``not_passed`` policy skips; ``always`` is the policy that corrects such a candidate.
    settings = _repair_settings(correct_when="always")
    job, corrector, _ = await _corrected_job(tmp_path, settings, monkeypatch, [])
    (handoff,) = corrector.calls
    assert handoff.count_repair == ()
    assert job.record["correction"]["count_repair"] == {
        "trigger": "count_only",
        "triggered": False,
        "max_rounds": None,
        "counts": [],
    }


@pytest.mark.asyncio
async def test_a_disabled_count_repair_is_inert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ``always``: the no-violated-row verdict of this fixture is skipped under ``not_passed``.
    settings = _repair_settings(correct_when="always", enabled=False)
    _, ledger = count_ledger(readings=None, tags=("en",))
    key, _ = _count_key(ledger)
    stages = with_count_plan(
        ScriptedStages(settings, transport=ScriptedTransport({key: DIFFERENT}))
    )

    def never(*_args: Any) -> Any:
        raise AssertionError("a disabled count repair must not be evaluated")

    monkeypatch.setattr(pipeline_module, "count_repair_counts", never)
    corrector = StubCorrector(state="not_completed")
    service, _, _ = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    job = await run_job(service, prompt=stages.plan_text, n=1)
    await service.aclose()
    (handoff,) = corrector.calls
    assert handoff.count_repair == () and "count_repair" not in job.record["correction"]


# --- decision 930: audit prompt bytes, the verified-count override and typed relations ----


def _verdicts(ledger: Any, status: RequirementStatus) -> tuple[ObservationVerdict, ...]:
    return tuple(
        ObservationVerdict(status, ObservationType.VISIBLE, "Seen.") for _ in ledger.requirements
    )


def test_a_measured_count_row_is_violated_with_its_numbers_and_others_are_kept() -> None:
    _, ledger = count_ledger(readings=None, tags=("en",))
    index = next(
        i for i, item in enumerate(ledger.requirements) if item.kind is RequirementKind.COUNT
    )
    kept = _verdicts(ledger, RequirementStatus.SATISFIED)
    fact = CountRepairFact(ledger.requirements[index].id, 3, 2)
    applied = apply_count_repair(ledger, kept, (fact,))
    assert applied[index] == ObservationVerdict(
        RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Verified count: 3 seen, 2 required."
    )
    assert [item for i, item in enumerate(applied) if i != index] == [
        item for i, item in enumerate(kept) if i != index
    ]
    assert apply_count_repair(ledger, kept, ()) is kept


def test_count_repair_facts_must_name_distinct_count_rows() -> None:
    _, ledger = count_ledger(readings=None, tags=("en",))
    count = next(item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    entity = next(item.id for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    for facts in (
        (CountRepairFact(entity, 3, 2),),
        (CountRepairFact(count, 3, 2), CountRepairFact(count, 1, 2)),
        (CountRepairFact("missing-id", 3, 2),),
    ):
        with pytest.raises(ObservationAuditError, match="do not match"):
            check_count_repair_facts(ledger, facts)
    for bad in (("", 3, 2), (count, 2, 2), (count, -1, 2), (count, True, 2), (count, 3, 2.0)):
        with pytest.raises(ValueError, match="invalid"):
            CountRepairFact(*bad)  # type: ignore[arg-type]


def _edit(ledger: Any, facts: tuple[CountRepairFact, ...]) -> tuple[Any, Any]:
    verdicts = _verdicts(ledger, RequirementStatus.VIOLATED)
    return render_edit_prompt(
        ledger=ledger,
        verdicts=verdicts,
        violated_indices=tuple(range(len(verdicts))),
        original_prompt="Two horses with black fur.",
        policy=policy(),
        source=source_entry(),
        count_repair=facts,
    )


def test_the_edit_call_keeps_its_bytes_without_a_count_and_pins_v14_with_one() -> None:
    _, ledger = count_ledger(readings=None, tags=("en",))
    count = next(item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    plain, plain_schema = _edit(ledger, ())
    default, default_schema = render_edit_prompt(
        ledger=ledger,
        verdicts=_verdicts(ledger, RequirementStatus.VIOLATED),
        violated_indices=tuple(range(len(ledger.requirements))),
        original_prompt="Two horses with black fur.",
        policy=policy(),
        source=source_entry(),
    )
    assert (plain.system_text, plain.user_text, plain_schema) == (
        default.system_text,
        default.user_text,
        default_schema,
    )
    assert json.loads(plain.user_text)["protocol_revision"] != COUNT_REPAIR_EDIT_REVISION
    assert "observed_count" not in plain.system_text + plain.user_text

    repaired, repaired_schema = _edit(ledger, (CountRepairFact(count, 3, 2),))
    document = json.loads(repaired.user_text)
    assert COUNT_REPAIR_EDIT_REVISION == "OBSERVATION_AUDIT_EDIT_V27" != OBSERVATION_AUDIT_REVISION
    assert document["protocol_revision"] == COUNT_REPAIR_EDIT_REVISION
    rows = [row for row in document["violated_requirements"] if "observed_count" in row]
    assert [(row["observed_count"], row["required_count"]) for row in rows] == [(3, 2)]
    assert repaired.system_text == plain.system_text + (
        " observed_count and required_count, where present, are the verified number of the "
        "counted object in SOURCE and the number the requirement needs: add the missing ones "
        "with add_missing_object, or remove only the extra ones with existing_object:remove, "
        "and change nothing else."
    )
    assert repaired_schema == plain_schema


def test_relation_rows_carry_their_entities_in_the_observe_call_only() -> None:
    prompt = "A cat on a red mat."
    items = (("entity", "cat"), ("entity", "mat"), ("relation", "cat on a red mat"))
    _, ledger = count_ledger(prompt, items, readings=None, tags=("en",))
    rendered, _ = render_observation_prompt(
        ledger=ledger,
        original_prompt=prompt,
        source=source_entry(),
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    rows = json.loads(rendered.user_text)["requirements"]
    for row, item in zip(rows, ledger.requirements, strict=True):
        if item.kind is RequirementKind.RELATION:
            labels = {entity.text for entity in ledger.requirements if entity.id in item.depends_on}
            assert set(row["related_entities"]) == labels and labels
        else:
            assert "related_entities" not in row
    assert "related_entities" not in json.dumps(_edit(ledger, ())[0].user_text)


# --- the driver plan for count cases with n omitted (decision 929) -------------------------


def test_the_count_n_plan_leaves_n_unset_only_for_the_count_cases() -> None:
    evaluation = ROOT / "configs" / "evaluation"
    raw = json.loads((evaluation / "r3-vast-generation-count-n-plan.json").read_bytes())
    base = json.loads((evaluation / "r3-vast-generation-plan.json").read_bytes())
    plan = drv.parse_plan(raw)
    unset = {case.case_id for case in plan.cases if case.n is None}
    assert unset == {"gen-cnt-01", "gen-cnt-02", "gen-cnt-03", "gen-cnt-04"}
    assert {case.n for case in plan.cases if case.case_id not in unset} == {1}
    # The same 30 registered prompts in the same order; only n and the output root differ.
    strip = ("n",)
    assert [{k: v for k, v in c.items() if k not in strip} for c in raw["cases"]] == [
        {k: v for k, v in c.items() if k not in strip} for c in base["cases"]
    ]
    assert raw["output_root"] != base["output_root"]
