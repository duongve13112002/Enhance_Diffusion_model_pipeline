"""Regression fixtures for independent admission of a bound entity."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unicodedata import normalize
from unittest.mock import AsyncMock

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import auto_reference_stage
from image_correction.auto_reference_client import AutoReferenceClientError, RetrievedBundle
from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.auto_references import edit_reference_payload, editor_reference_image_id
from image_correction.concept_pool_scoring import pool_of, rank_concepts
from image_correction.contracts import CorrectionPolicy
from image_correction.generation_concept_selection import PromptSources
from image_correction.generation_keyword_evidence import (
    reference_stage_record,
    valid_reference_stage_record,
)
from image_correction.generation_pipeline import (
    CorrectionOutcome,
    GenerationPipelineService,
    StageContext,
    StageFailureError,
    _generation_reference_payload,
)
from image_correction.generation_references import frozen_bundle_withheld
from image_correction.image_generation import GenerationError
from image_correction.reference_dispatch import observe_generation_dispatch
from image_correction.route_a_evidence import RouteAPick
from tests.support.generation_prose import prose_ledger
from tests.unit.auto_reference_doubles import NOW, Ref, ScriptedJudge
from tests.unit.route_a_doubles import PoolDouble, selection_settings
from tests.unit.test_auto_reference_frozen_bundle import frozen_input
from tests.unit.test_auto_reference_stage import PLANNER as EDIT_PLANNER
from tests.unit.test_auto_reference_stage import (
    Harness,
    _ledger,
    _references,
    _request,
    _run,
    _source,
)
from tests.unit.test_auto_references import _allocate, _edited, _material
from tests.unit.test_generation_entity_span_rows import _read
from tests.unit.test_generation_reference_verification import ScriptedVerifier, verify
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    Service,
    _client,
    _refs,
    _retrieve,
    _two_keywords,
    retrieval_settings,
)
from tests.unit.test_generation_retrieval_attacks import PLANNER, _set
from tests.unit.test_reference_generation import TransportBoundaryDouble, client_config, png_refs
from tests.unit.test_route_a_provider import (
    Lease,
    VlmClientDouble,
    local_settings,
    local_stage,
    owned,
)
from tests.unit.test_route_a_retrieval import V3Service


def _stage_context() -> StageContext:
    """A real context for ``_call_with_retry``; these generator doubles read none of it."""
    return StageContext(
        job_id="reffix-job",
        submission=SimpleNamespace(),
        deadline_monotonic=0.0,
        cancelled=lambda: False,
    )


@given(st.sampled_from(["phở bò", "éclair", "蓝灯", "лампа"]), st.booleans())
def test_overlong_composition_preserves_the_independently_affirmed_span(
    entity: str, decompose: bool
) -> None:
    raw = normalize("NFD", entity) if decompose else entity
    prompt = f"{raw} very bright"
    original, ledger = prose_ledger(
        prompt, [("entity", raw, []), ("attribute", "very bright", [0])]
    )
    before = _set(original, ledger, max_keyword_characters=len(entity))
    after, _, calls = _read(prompt, before, "affirmed")
    assert [item.query for item in after.requested] == [entity]
    assert len(calls) == 1


@pytest.mark.parametrize("answer", ["negated", "not_plain", "unknown"])
def test_an_independently_unaffirmed_span_remains_unsupported(answer: str) -> None:
    prompt = "lamp very bright"
    original, ledger = prose_ledger(
        prompt, [("entity", "lamp", []), ("attribute", "very bright", [0])]
    )
    after, _, calls = _read(prompt, _set(original, ledger, max_keyword_characters=4), answer)
    assert not after.requested
    assert len(calls) == 1


def test_foreign_offsets_refuse_the_batch_before_the_reader() -> None:
    prompt = "lamp very bright"
    original, ledger = prose_ledger(
        prompt, [("entity", "lamp", []), ("attribute", "very bright", [0])]
    )
    before = _set(original, ledger, max_keyword_characters=4)
    (candidate,) = before.keywords
    before = replace(before, keywords=(replace(candidate, source_span=(1, 5)),))
    after, record, calls = _read(prompt, before, "affirmed")
    assert not after.requested
    assert record["judge"]["failure"] == "judge_failed"
    assert not calls


@pytest.mark.parametrize("reserve", [0, 1])
def test_freeze_budget_includes_refill_capacity_separately_from_the_send_limit(
    reserve: int,
) -> None:
    keywords = _two_keywords()
    service = Service(_refs(keywords))
    settings = retrieval_settings(
        per_keyword_max_references=1,
        reference_verification={**REFERENCE_VERIFICATION, "max_refills_per_concept": reserve},
    )
    result = _retrieve(keywords, lambda: _client(service), config=settings)
    assert len(result.bundle.references) == 2
    assert len(result.reserve) == reserve
    assert json.loads(service.requests[0].content)["per_keyword_max_references"] == 1 + reserve
    if reserve:
        (candidate,) = result.reserve
        target = candidate.reference.blob_id
        assert all(not req.url.path.endswith(target) for req in service.requests)
        assert candidate.read() == service.built.blobs[target]
        assert candidate.read() == service.built.blobs[target]
        assert sum(req.url.path.endswith(target) for req in service.requests) == 1


def test_single_verification_call_leaves_no_reserve_budget() -> None:
    settings = retrieval_settings(
        reference_verification={
            **REFERENCE_VERIFICATION,
            "max_refills_per_concept": 1,
            "max_calls_per_job": 1,
        },
    )
    assert settings.refill_reserve_per_keyword == 0


@pytest.mark.parametrize(("refills", "calls"), [(0, 3), (1, 1), (1, 3)])
def test_foreign_catalogue_member_is_rejected_before_blob_io(refills: int, calls: int) -> None:
    keywords = _two_keywords()
    cat = keywords.requested[0].requirement_id
    service = V3Service(_refs(keywords))
    settings = retrieval_settings(
        concept_selection=selection_settings(),
        catalogue_required=True,
        reference_verification={
            **REFERENCE_VERIFICATION,
            "max_refills_per_concept": refills,
            "max_calls_per_job": calls,
        },
    )
    result = _retrieve(
        keywords,
        lambda: _client(service),
        config=settings,
        picks=(RouteAPick(cat, "cat", "d" * 64, ("asset-cat-1",)),),
    )
    assert not result.bundle.references
    assert [req.method for req in service.requests] == ["POST"]


@given(
    same_requirement=st.booleans(),
    same_record=st.booleans(),
    same_asset=st.booleans(),
    second_kept=st.booleans(),
)
def test_frozen_reuse_requires_each_kept_binding(
    same_requirement: bool, same_record: bool, same_asset: bool, second_kept: bool
) -> None:
    blob = "a" * 64
    first = ("req-1", "record-1", "asset-1", blob)
    second = (
        "req-1" if same_requirement else "req-2",
        "record-1" if same_record else "record-2",
        "asset-1" if same_asset else "asset-2",
        blob,
    )
    references = tuple(
        SimpleNamespace(
            requirement_ids=(req,), record_id=record, reference_asset_id=asset, blob_id=sha
        )
        for req, record, asset, sha in ((first, second) if second_kept else (first,))
    )
    bundle = SimpleNamespace(
        reference_verification=SimpleNamespace(status="verified"),
        merged_concepts=None,
        references=references,
        allocations=(),
    )
    refused = frozen_bundle_withheld(bundle, frozenset((first, second)), verification_on=True)
    assert refused == (None if second_kept or first == second else "frozen_member_unverified")


def test_refill_configuration_requires_its_limit() -> None:
    settings = {**REFERENCE_VERIFICATION}
    del settings["max_refills_per_concept"]
    with pytest.raises(ValidationError, match="must declare every setting"):
        retrieval_settings(reference_verification=settings)


def test_deferred_reads_keep_the_bundle_byte_bound_and_original_deadline() -> None:
    from tests.unit import test_auto_reference_client as doubles

    built = doubles._built()
    service = doubles.Service(built)
    largest = max(map(len, built.blobs.values()))
    with pytest.raises(AutoReferenceClientError, match="blob_total_exceeds_bound"):
        doubles._client(service, max_total_blob_bytes=largest, max_blob_bytes=largest).retrieve(
            doubles.REQUEST,
            now=doubles.NOW,
            defer_blobs=True,
        )
    assert [req.method for req in service.requests] == ["POST"]

    service = doubles.Service(built)
    clock = doubles.Clock()
    result = doubles._client(service, clock=clock).retrieve(
        doubles.REQUEST,
        now=doubles.NOW,
        defer_blobs=True,
    )
    member = next(iter(result.blobs))
    assert member in result.blobs
    clock.now += 31
    with pytest.raises(AutoReferenceClientError, match="deadline_exceeded"):
        result.blobs[member]
    assert [req.method for req in service.requests] == ["POST"]


def test_edit_reader_can_affirm_a_checked_entity_after_the_composition_limit() -> None:
    text = "green blue lamp"
    original, ledger = prose_ledger(
        text, [("entity", "lamp", []), ("attribute", "green", [0]), ("attribute", "blue", [0])]
    )
    excerpts: list[tuple[str, ...]] = []

    def reader(questions):
        excerpts.extend(question.excerpts for question in questions)
        return {question.requirement_id: "affirmed" for question in questions}

    result = extract_reference_keywords(
        ledger,
        None,
        original=original,
        planner_settings=PLANNER.model_copy(update={"max_stated_items": 1}),
        max_keywords=1,
        negation_judge=reader,
        second_reader=True,
    )
    assert excerpts == [("lamp",)]
    assert [item.query for item in result.requested] == ["lamp"]


@pytest.mark.parametrize("field", ["job_id", "profile_sha256", "bundle_sha256", "source_sha256"])
def test_reference_record_refuses_foreign_or_stale_evidence(field: str) -> None:
    binding = {"job_id": "reference-job", "profile_sha256": "a" * 64, "bundle_sha256": "b" * 64}
    record = reference_stage_record(binding)
    assert valid_reference_stage_record(record, **binding)
    assert not valid_reference_stage_record({**record, field: "different"}, **binding)


@given(primary_agrees=st.booleans(), pool_authorizes=st.booleans(), budget=st.integers(0, 2))
@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_edit_payload_needs_its_own_pool_and_audit(
    tmp_path: Path,
    primary_agrees: bool,
    pool_authorizes: bool,
    budget: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    primary, reserve = Ref("hat-1", raw=0.92), Ref("hat-2", raw=0.89)
    assets = ("asset-hat-1", "asset-hat-2") if pool_authorizes else ("asset-foreign",)
    pool = PoolDouble({"hat": [("hat", "Hat", assets)]})
    client = VlmClientDouble(
        owned(
            json.dumps(
                {
                    "reading": "The request names the hat.",
                    "relations": {"C1": "same"},
                }
            )
        )
    )
    profile = local_settings(
        stage_seconds=1600,
        max_calls_per_job=1,
        context_mode="none",
    )
    selector, _ = local_stage(
        Lease(client),
        pool=pool,
        stage_seconds=1600,
        max_calls_per_job=1,
        context_mode="none",
    )
    service = V3Service(
        {harness.hat: [primary, reserve]},
        signer="correction_retrieval",
    )
    judge = ScriptedJudge(
        default="mismatch",
        consistency={"K1_reference_1": "consistent" if primary_agrees else "contradicts"},
    )
    harness.stage = AutoReferenceStage(
        settings=_references(
            per_keyword_max_references=1,
            max_keywords=2,
            catalogue={"selection": profile, "reserve_per_keyword": 1},
        ),
        planner_settings=EDIT_PLANNER,
        client_factory=lambda: _client(service, principal_id="correction_retrieval"),
        judge=judge,
        project_root=tmp_path,
        clock=lambda: NOW,
        max_source_bytes=1_000_000,
        concept_selector_factory=lambda: selector,
    )
    placement_budgets = []
    synthesize = auto_reference_stage.plan_reference_edits

    def capture(*args, **kwargs):
        placement_budgets.append(kwargs["placement"].max_extra_calls)
        return synthesize(*args, **{**kwargs, "placement": None})

    harness.stage._placement_limits = object()
    harness.stage._placement_transport = lambda **kwargs: pytest.fail("unexpected placement")
    with monkeypatch.context() as patch:
        patch.setattr(auto_reference_stage, "plan_reference_edits", capture)
        result = _run(
            harness,
            ledger,
            original,
            _source(tmp_path),
            request=_request(policy=CorrectionPolicy(max_extra_vlm_calls=budget)),
        )
    spent = len(client.calls) + max(0, len(judge.calls) - 1)
    assert placement_budgets == [max(0, budget - spent)]
    gets = [req for req in service.requests if req.method == "GET"]
    if not budget:
        assert not service.requests and not client.calls
        assert not result.blobs
    elif not pool_authorizes:
        assert not gets and not result.blobs
        assert result.evidence.retrieval_failure == "bundle_concept_binding_mismatch"
    else:
        sent_ids = {
            item.record_id for item in result.evidence.catalogue_references or () if item.verified
        }
        if primary_agrees:
            assert len(gets) == 1
            assert sent_ids == {"hat-1"}
        elif budget >= 2:
            assert len(gets) == 2
            assert sent_ids == {"hat-2"}
        else:
            assert len(gets) == 1
            assert not sent_ids
        assert len(result.blobs) == len(sent_ids)
        assert result.evidence.catalogue_selection[harness.cat] == "pool_empty"
        assert all(
            req.method == "GET" or json.loads(req.content)["keywords"][0]["concept_id"] == "hat"
            for req in service.requests
        )


def test_laptop_catalogue_selector_and_edit_reserve_are_required() -> None:
    from image_correction.config import RuntimeSettings
    from tests.unit.test_r3_gen_8gb_profile import raw_example

    raw = raw_example()
    settings = RuntimeSettings.model_validate(raw)
    selector = settings.generation_pipeline.retrieval.concept_selection
    assert selector.provider_id == "local" and selector.vlm_stage == "planner"
    assert settings.correction.references.catalogue.reserve_per_keyword == 1
    del raw["generation_pipeline"]["retrieval"]["concept_selection"]
    with pytest.raises(ValidationError, match="requires concept_selection"):
        RuntimeSettings.model_validate(raw)
    raw = raw_example()
    del raw["correction"]["references"]["catalogue"]["reserve_per_keyword"]
    with pytest.raises(ValidationError, match="reserve_per_keyword"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("section", "block", "key"),
    [
        ("generation_pipeline", "retrieval", "catalogue_required"),
        ("correction", "references", "catalogue"),
    ],
)
def test_catalogue_policy_cannot_be_omitted(section: str, block: str, key: str) -> None:
    from image_correction.config import RuntimeSettings
    from tests.unit.test_r3_gen_8gb_profile import raw_example

    raw = raw_example()
    del raw[section][block][key]
    if key == "catalogue_required":
        del raw[section][block]["concept_selection"]
    with pytest.raises(ValidationError, match="must declare every setting"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("foreign", [False, True])
def test_verified_freeze_can_cover_a_subset_of_the_requested_edit_keywords(
    tmp_path: Path, foreign: bool
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    harness.stage = AutoReferenceStage(
        settings=_references(
            max_keywords=2,
            catalogue={"selection": local_settings(), "reserve_per_keyword": 1},
        ),
        planner_settings=EDIT_PLANNER,
        client_factory=lambda: pytest.fail("frozen edit must not query knowledge"),
        judge=harness.judge,
        project_root=tmp_path,
        clock=lambda: NOW,
        max_source_bytes=1_000_000,
        concept_selector_factory=lambda: pytest.fail("frozen edit must not select again"),
    )
    bundle = harness.built.bundle
    (kept,) = [row for row in bundle.keywords if row.requirement_id == harness.hat]
    if foreign:
        kept = kept.model_copy(update={"requirement_id": "req-foreign"})
    subset = bundle.model_copy(update={"keywords": (kept,)})
    frozen = frozen_input(
        harness,
        retrieved=RetrievedBundle(subset, harness.built.bundle_bytes, harness.built.blobs),
        catalogue_bound=True,
    )
    result = _run(harness, ledger, original, _source(tmp_path), frozen=frozen)
    assert harness.factory_calls == 0
    if foreign:
        assert result.evidence.retrieval_failure == "bundle_keyword_mismatch"
        assert not result.blobs
    else:
        assert result.evidence.retrieval_failure is None
        assert result.evidence.catalogue_selection == {
            harness.hat: "frozen_catalogue_bound",
            harness.cat: "frozen_catalogue_unselected",
        }
        assert result.blobs


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "subject"),
    [
        ("vn-01-r2", "áo tứ thân"),
        ("vn-02-r2", "phở bò"),
        ("vn-04-r2", "Cầu Vàng"),
        ("vn-04-r3", "Cầu Vàng"),
    ],
)
async def test_cultural_replay_reaches_verified_dispatch(case_id: str, subject: str) -> None:
    from image_correction.reference_dispatch import observe_generation_dispatch

    prompt = f"{subject} very bright"
    original, ledger = prose_ledger(
        prompt, [("entity", subject, []), ("attribute", "very bright", [0])]
    )
    before = _set(original, ledger, max_keyword_characters=len(subject))
    assert not before.requested
    after, _, _ = _read(prompt, before, "affirmed")
    (keyword,) = after.requested
    seed = Ref("cultural-view")
    pool = PoolDouble({keyword.query: [("cultural-concept", subject, ("asset-cultural-view",))]})
    client = VlmClientDouble(owned('{"reading":"Same entity","relations":{"C1":"same"}}'))
    selector, _ = local_stage(Lease(client), pool=pool, context_mode="none")
    record = selector.new_record()
    try:
        selection = await selector.select(
            job_id=case_id,
            allow_cloud=False,
            original_prompt_sha256=ledger.original_prompt_sha256,
            keywords=after.requested,
            record=record,
            sources=PromptSources(
                {"original": prompt}, {"original": ledger.original_prompt_sha256}
            ),
        )
    finally:
        await selector.close()
    picks = selection.route_a_picks()
    assert len(picks) == 1
    service = V3Service({keyword.requirement_id: [seed]})
    outcome = _retrieve(
        after,
        lambda: _client(service),
        picks=picks,
        job_id=case_id,
        config=retrieval_settings(
            catalogue_required=True,
            concept_selection=selection_settings(),
            reference_verification=REFERENCE_VERIFICATION,
        ),
    )
    verified = verify(
        ScriptedVerifier(), outcome.bundle, dict(outcome.images), ledger, text=prompt, owner=case_id
    )
    assert verified.status == "verified"
    (kept,) = verified.bundle.references
    assert kept.requirement_ids == (keyword.requirement_id,)
    wire = (outcome.images[kept.blob_id],)

    async def dispatch(_context, _call, _prompt, images):
        assert images == wire
        observe_generation_dispatch(tuple(range(len(images))))
        return "dispatched"

    payload = _generation_reference_payload(verified.bundle, {})
    run = SimpleNamespace(
        record={"reference_payload": payload},
        context=_stage_context,
        reference_origins=("automatic",),
        original_prompt_transport_attempts=None,
    )
    admission_check = AsyncMock()
    stage = SimpleNamespace(
        _stages=SimpleNamespace(generate_call=dispatch),
        _check_stage_admission=admission_check,
        _durably_stopped=lambda _run: False,
    )
    assert (
        await GenerationPipelineService._call_with_retry(
            stage, run, None, prompt, wire, SimpleNamespace(generator_busy_retries=0)
        )
        == "dispatched"
    )
    assert payload["sent"] == payload["dispatches"] == 1
    admission_check.assert_awaited_once_with(run)


def test_laptop_selector_bounds_the_shortlist_from_a_larger_catalogue() -> None:
    from tests.unit.test_r3_gen_8gb_profile import raw_example

    selector = raw_example()["generation_pipeline"]["retrieval"]["concept_selection"]
    vectors = {f"concept-{key}": ((1.0, 0.0),) for key in range(64)}
    vectors["concept-63"] = ((0.0, 1.0),)
    ranked = rank_concepts((0.0, 1.0), vectors)
    pool = pool_of(ranked, selector["max_pool_candidates"], 0.0)
    assert len(ranked) == 64
    assert len(pool) == selector["max_pool_candidates"]
    assert pool[0] == ("concept-63", 1.0)


def test_dispatch_diagnostics_distinguish_edition_plan_from_actual_payload() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan, total_reference_limit=1)
    result = SimpleNamespace(evidence=evidence, overlay=prepared.overlay)
    (allocated,) = [item for item in prepared.overlay.allocations if item.outcome == "sent"]
    before_editor = edit_reference_payload(result, ())
    assert before_editor["sent"] == 0
    assert before_editor["dropped"]["editor_not_dispatched"] == 1
    dispatched = editor_reference_image_id(allocated.reference_asset_id)
    after_editor = edit_reference_payload(result, (dispatched, dispatched))
    assert after_editor["sent"] == 1
    assert after_editor["wire_sent"] == 1
    assert "editor_not_dispatched" not in after_editor["dropped"]


@pytest.mark.parametrize("include_automatic", [False, True])
def test_edit_payload_deduplicates_receipts_within_each_origin(include_automatic: bool) -> None:
    users = ("same-id", "same-id", "user-2")
    automatic = ("same-id", "same-id") if include_automatic else ()
    payload = edit_reference_payload(None, automatic, users, dispatches=2)
    assert payload["sent"] == int(include_automatic)
    assert payload["user_sent"] == 2
    assert payload["wire_sent"] == 2 + int(include_automatic)
    assert payload["dispatches"] == 2


def test_generate_edit_payload_is_attached_only_to_the_bound_correction() -> None:
    handoff = SimpleNamespace(
        candidate_sha256="source",
        ledger=SimpleNamespace(sha256="ledger"),
        frozen_service_ids=(None, None),
        user_references=(),
    )
    outcome = CorrectionOutcome(
        correction_job_id="job-edit",
        state="completed",
        reason_code=None,
        source_sha256="source",
        ledger_sha256="ledger",
        bundle_id=None,
        bundle_sha256=None,
        result_sha256=None,
        cap_reasons=(),
        passed=False,
        reference_payload={"sent": 1, "reserve_used": 1, "genuine_no_match": 2},
    )
    record = GenerationPipelineService._correction_record(handoff, outcome)
    assert record["reference_payload"] == outcome.reference_payload
    foreign = GenerationPipelineService._correction_record(
        handoff,
        replace(outcome, source_sha256="foreign"),
    )
    assert foreign["status"] == "binding_mismatch"
    assert "reference_payload" not in foreign


@pytest.mark.asyncio
async def test_user_only_send_does_not_count_as_automatic_reference(tmp_path: Path) -> None:
    from image_correction.reference_generation import ReferenceGenerationClient

    config = client_config()
    transport = TransportBoundaryDouble(config.identity, managed=True)
    refs = tuple(png_refs(1))
    payload = _generation_reference_payload(None, {})
    record = {"reference_payload": payload, "reference_send": {"transmitted": False}}
    run = SimpleNamespace(
        record=record,
        context=_stage_context,
        reference_origins=("user",),
        original_prompt_transport_attempts=None,
    )
    async with ReferenceGenerationClient(
        config, tmp_path, lambda: "dummy", transport=transport
    ) as client:

        async def generate(_context, _call, prompt, images):
            return await client.generate(prompt, images, size="32x32", seed=5)

        admission_check = AsyncMock()
        service = SimpleNamespace(
            _stages=SimpleNamespace(generate_call=generate),
            _check_stage_admission=admission_check,
            _durably_stopped=lambda _run: False,
        )
        await GenerationPipelineService._call_with_retry(
            service, run, None, "fixture", refs, SimpleNamespace(generator_busy_retries=0)
        )
    (call,) = transport.calls
    assert tuple(part[1] for part in call["image"]) == refs
    assert record["reference_send"]["transmitted"] is True
    assert (payload["found"], payload["sent"], payload["dispatches"]) == (0, 0, 1)
    assert (payload["user_sent"], payload["wire_sent"]) == (1, 1)
    admission_check.assert_awaited_once_with(run)


@pytest.mark.asyncio
@pytest.mark.parametrize("refused", [False, True])
async def test_generation_payload_receipt_is_written_at_dispatch(refused: bool) -> None:
    payload = _generation_reference_payload(
        None,
        {
            "concept_selection": {
                "keywords": [
                    {"requirement_id": "uncovered", "outcome": "pool_empty"},
                    {"requirement_id": "failed", "outcome": "pool_failed"},
                ]
            },
        },
    )
    assert payload["genuine_no_match"] == 1
    assert payload["sent"] == 0
    payload["planned_reserve"] = 1
    record = {"reference_payload": payload, "reference_send": {"transmitted": False}}
    admission_check = AsyncMock()

    async def generate(context, call, prompt, references):
        admission_check.assert_awaited_once_with(run)
        assert not record["reference_send"]["transmitted"]
        assert payload["sent"] == 0
        if refused:
            raise StageFailureError("fixture_local_preflight")
        observe_generation_dispatch(tuple(range(len(references))))
        assert record["reference_send"]["transmitted"]
        assert payload["sent"] == len(references) == 2
        assert payload["reserve_used"] == 1
        return "dispatched"

    service = SimpleNamespace(
        _stages=SimpleNamespace(generate_call=generate),
        _check_stage_admission=admission_check,
        _durably_stopped=lambda _run: False,
    )
    run = SimpleNamespace(
        record=record,
        context=_stage_context,
        reference_origins=("automatic", "reserve"),
        original_prompt_transport_attempts=None,
    )

    async def call():
        return await GenerationPipelineService._call_with_retry(
            service,
            run,
            None,
            "fixture",
            (b"primary", b"reserve"),
            SimpleNamespace(generator_busy_retries=0),
        )

    if refused:
        with pytest.raises(StageFailureError, match="fixture_local_preflight"):
            await call()
        assert payload["dispatches"] == payload["sent"] == 0
        assert not record["reference_send"]["transmitted"]
    else:
        assert await call() == "dispatched"
        assert payload["dispatches"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_on_retry", [False, True])
async def test_busy_retry_checks_admission_again_before_dispatch(cancel_on_retry: bool) -> None:
    payload = _generation_reference_payload(None, {})
    record = {"reference_payload": payload, "reference_send": {"transmitted": False}}
    run = SimpleNamespace(
        record=record,
        context=_stage_context,
        reference_origins=("automatic",),
        original_prompt_transport_attempts=None,
    )
    events: list[str] = []

    async def check_admission(candidate):
        assert candidate is run
        events.append("admission")
        if cancel_on_retry and payload["dispatches"]:
            raise asyncio.CancelledError

    async def generate(_context, _call, _prompt, references):
        assert references == (b"primary",)
        assert events[-1] == "admission"
        events.append("dispatch")
        observe_generation_dispatch((0,))
        if payload["dispatches"] == 1:
            raise GenerationError("overloaded")
        return "dispatched"

    sleep = AsyncMock()
    service = SimpleNamespace(
        _stages=SimpleNamespace(generate_call=generate),
        _check_stage_admission=check_admission,
        _durably_stopped=lambda _run: False,
        _sleep=sleep,
    )
    admission = SimpleNamespace(generator_busy_retries=1, generator_busy_backoff_seconds=0.25)

    async def call():
        return await GenerationPipelineService._call_with_retry(
            service, run, None, "fixture", (b"primary",), admission
        )

    if cancel_on_retry:
        with pytest.raises(asyncio.CancelledError):
            await call()
        assert events == ["admission", "dispatch", "admission"]
        assert payload["dispatches"] == 1
    else:
        assert await call() == "dispatched"
        assert events == ["admission", "dispatch", "admission", "dispatch"]
        assert payload["dispatches"] == 2
    assert record["generator_errors"] == ["overloaded"]
    assert record["reference_send"]["transmitted"]
    sleep.assert_awaited_once_with(0.25)
