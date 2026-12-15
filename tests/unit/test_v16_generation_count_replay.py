"""Scripted gen-cnt-01 replay through the generation reader and correction gate."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.add_counts import CountForm, CountReading
from image_correction.audit_plan import (
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.auto_reference_stage import FrozenBundleInput
from image_correction.config import RequirementPlannerSettings
from image_correction.correction_gate import PriorGenerationMaterial, RequirementAuditCoordinator
from image_correction.count_reader import CountReaderReceipt
from image_correction.generation_pipeline import (
    GenerationPipelineService,
    GenerationSubmission,
    PlanOutcome,
    StageContext,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.generation_resume import (
    PLAN_SCHEMA,
    PLAN_UNAVAILABLE,
    ResumeRefusedError,
    encode_document,
)
from image_correction.language_fields import ledger_count_readings
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    PlacementAnchor,
    PlacementCode,
    PlacementReply,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.prompts import PromptRole
from image_correction.qwen_client import OwnedRawResponse
from image_correction.reader_judges import reader_judge
from image_correction.requirement_planner import PlannerAttemptKind, PlannerProviderKind
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE
from tests.config_factories import make_requirement_planner_service
from tests.unit.generation_pipeline_doubles import ScriptedStages
from tests.unit.test_c11_haiku_laptop_overlay import GEN_FLOW, OVERLAY, _composed, _load
from tests.unit.test_correction_gate import ScriptedAuditor, _gate_invocation
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_pipeline_runtime import context, stages
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_missing_object_placement import LIMITS
from tests.unit.test_planner_v16_binding import replay_cases
from tests.unit.test_requirement_planner import ScriptedProvider

MODEL = "claude-haiku-5-5"


class GenerationReaderDouble:
    def __init__(self, value: int | None) -> None:
        self.value = value
        self.requests: list[dict[str, Any]] = []
        self.replies: list[NegationJudgeReply] = []

    def __call__(self, **call: Any) -> NegationJudgeReply:
        request = json.loads(call["user_text"])
        self.requests.append(request)
        reply = {
            "request_sha256": request["request_sha256"],
            "verdicts": [{"id": item["id"], "verdict": "affirmed"} for item in request["segments"]],
        }
        if "count_targets" in request:
            (target,) = request["count_targets"]
            assert "value" not in target
            reading = (
                None
                if self.value is None
                else {
                    "basis": "total",
                    "value": self.value,
                    "unit": "single",
                    "quantity_quote": "four",
                    "noun_quote": "orange traffic cones",
                }
            )
            reply.update(
                count_request_sha256=request["count_request_sha256"],
                counts=[{"count_id": target["count_id"], "reading": reading}],
            )
        content = json.dumps(reply)
        result = NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), MODEL, MODEL
        )
        self.replies.append(result)
        return result


def gen_prompt() -> tuple[str, dict[str, Any]]:
    _, raw, _, body, _ = replay_cases()[0]
    rows = body["requirements"]
    for item in rows:
        item["polarity"] = "affirmative"
    for item in rows[:2]:
        item["plain_noun_phrase"] = True
    rows[2].update(
        count_basis="total",
        count_value=4,
        count_unit="single",
        count_quote="four",
        count_noun_quote="orange traffic cones",
    )
    rows[4].update(relation_type="on", relation_anchor=1)
    return raw, body


def generation_stage(
    reader: GenerationReaderDouble, *, route: str = "reader"
) -> tuple[ProductionGenerationStages, ScriptedProvider, RequirementPlannerSettings]:
    profile = _load(
        _composed(
            overlays=(
                GEN_FLOW,
                OVERLAY,
                "configs/overlays/planner-wire-v16.example.yaml",
            )
        )
    )
    planner_settings = profile.requirement_planner
    assert planner_settings is not None and planner_settings.wire_revision == "v16"
    assert planner_settings.count_verdict.route == "reader"
    assert profile.generation_pipeline is not None
    if route == "none":
        planner_settings = planner_settings.model_copy(
            update={
                "count_verdict": planner_settings.count_verdict.model_copy(update={"route": route})
            }
        )
    _, body = gen_prompt()
    provider = ScriptedProvider(PlannerProviderKind.CLAUDE, [json.dumps(body)])
    provider.descriptor = provider.descriptor.model_copy(
        update={"provider_id": "claude", "model_id": MODEL}
    )
    planner = make_requirement_planner_service(
        primary=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=planner_settings.language_fields.max_quote_characters,
    )
    stage, _, _ = stages(settings=profile.generation_pipeline, planner=planner)
    stage._planner_settings = planner_settings
    stage._second_reader = reader
    stage._second_reader_identity = {"model_id": MODEL}
    return stage, provider, planner_settings


def correction_admission(
    tmp_path: Path,
    outcome: PlanOutcome,
    generation: StageContext,
    stage: ProductionGenerationStages,
    planner_settings: RequirementPlannerSettings,
    reader: GenerationReaderDouble,
    *,
    placement_value: int = 4,
) -> PlacementCode | None:
    ledger, raw = outcome.ledger, generation.submission.prompt
    job_id = generation.job_id
    invocation = _gate_invocation(tmp_path)
    consent = generation.submission.allow_cloud
    request = invocation.request.model_copy(
        update={
            "original_prompt": raw,
            "policy": invocation.request.policy.model_copy(update={"allow_cloud": consent}),
        }
    )
    envelope = generation_prompt_envelope(job_id, PromptRole.ORIGINAL, raw)
    prior = PriorGenerationMaterial(
        ledger,
        ledger.sha256,
        FrozenBundleInput(None, "generation_retrieval", job_id, envelope.sha256),
        count_receipt=outcome.count_receipt,
    )
    invocation = replace(
        invocation,
        request=request,
        planning=invocation.planning.model_copy(
            update={"original_prompt": envelope, "allow_cloud": consent}
        ),
        audit=replace(invocation.audit, request=request),
        prior=prior,
    )
    auditor = RequirementAuditCoordinator(
        planner=stage._planner,
        auditor=ScriptedAuditor(mode="no_op"),
        count_reader=reader,
        count_reader_identity={"model_id": MODEL},
        count_reader_settings=(
            planner_settings if planner_settings.count_verdict.route == "reader" else None
        ),
    )
    anchor = next(
        index for index, row in enumerate(ledger.requirements) if row.text == "an empty parking lot"
    )
    indices = tuple(index for index in range(len(ledger.requirements)) if index != anchor)
    cones = "orange traffic cones"
    proposals = {
        index: EditProposal("add_missing_object", cones, EditOperationKind.ADD, "Add the cones.")
        for index in indices
    }
    observations = tuple(
        ObservationVerdict(
            RequirementStatus.SATISFIED if index == anchor else RequirementStatus.VIOLATED,
            ObservationType.VISIBLE if index == anchor else ObservationType.NOT_OBSERVED,
            "scripted observation",
        )
        for index in range(len(ledger.requirements))
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=observations,
        proposals=proposals,
        policy=request.policy.model_copy(update={"placement_approval": "review_required"}),
        limits=LIMITS,
    )
    assert not grouped.failures, grouped
    (group,) = grouped.groups
    verdict = auditor._read_edit_counts(invocation, ledger, indices, proposals, True)
    host = (0.05, 0.25, 0.95, 0.9)
    reply = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=PlacementAnchor("an empty parking lot", "on", host),
        anchor_keep_index=anchor,
        keep_boxes={anchor: (host,)},
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=(
            (0.15, 0.5, 0.25, 0.65),
            (0.33, 0.5, 0.43, 0.65),
            (0.51, 0.5, 0.61, 0.65),
            (0.69, 0.5, 0.79, 0.65),
        ),
        status="proposed",
        reading=CountReading(CountForm.TOTAL, placement_value, "four orange traffic cones"),
    )
    decision = validate_placement(
        ledger,
        group,
        reply,
        LIMITS,
        original_prompt=raw,
        count_verdicts=() if verdict is None else verdict.verdicts,
    )
    return decision.code


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route,value,placement_value",
    [("reader", 4, 4), ("reader", None, 4), ("reader", 5, 4), ("reader", 5, 5), ("none", 4, 4)],
)
async def test_gen_cnt_01_reuses_retrieval_reader_for_correction(
    tmp_path: Path, route: str, value: int | None, placement_value: int
) -> None:
    reader = GenerationReaderDouble(value)
    stage, provider, planner_settings = generation_stage(reader, route=route)
    raw, _ = gen_prompt()
    original = context(raw)
    generation = replace(original, submission=replace(original.submission, allow_cloud=True))
    outcome = await stage.plan(generation)
    assert outcome.ledger_trusted
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    by_id = {row.id: row for row in outcome.ledger.requirements}
    (relation,) = (row for row in by_id.values() if row.kind is RequirementKind.RELATION)
    assert (relation.source.start, relation.source.end) == (43, 45)
    assert {by_id[target].text for target in relation.depends_on} == {
        "orange traffic cones",
        "an empty parking lot",
    }
    (count,) = ledger_count_readings(outcome.ledger).values()
    assert (count.basis, count.value) == ("total", 4)
    assert len(reader.requests) == 1 and reader.requests[0]["segments"], outcome.keyword_set
    assert ("count_targets" in reader.requests[0]) == (route == "reader")
    expected = None if (route, value) == ("reader", 4) else PlacementCode.COUNT_VERDICT_REQUIRED
    assert (
        correction_admission(
            tmp_path,
            outcome,
            generation,
            stage,
            planner_settings,
            reader,
            placement_value=placement_value,
        )
        is expected
    )
    assert len(reader.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["none", "job", "job-with-valid-digest", "prompt", "reply", "graph", "drop", "file"]
)
async def test_generation_count_receipt_survives_only_its_own_durable_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    raw, _ = gen_prompt()
    reader = GenerationReaderDouble(4)
    stage, _, planner_settings = generation_stage(reader)
    settings = corrected(correct_when="always")
    planned: list[tuple[StageContext, PlanOutcome]] = []

    class CountStages(ScriptedStages):
        async def plan(self, context: StageContext) -> PlanOutcome:
            outcome = await stage.plan(context)
            assert outcome.count_receipt is not None
            planned.append((context, outcome))
            return replace(outcome, keyword_set=None, keyword_judge_record=None)

    write = GenerationPipelineService._store_stage_document

    async def alter(self: Any, run: Any, kind: str, document: Any) -> None:
        if kind == "plan" and change not in {"none", "file"}:
            document = json.loads(json.dumps(document))
            if change == "drop":
                del document["prompt_counts"]
                document["schema"] = PLAN_SCHEMA
                await write(self, run, kind, document)
                return
            receipt = document["prompt_counts"]
            field, replacement = {
                "job": ("job_id", "gen-other"),
                "job-with-valid-digest": ("job_id", "gen-other"),
                "reply": ("reply_sha256", "c" * 64),
                "graph": ("ledger_sha256", "d" * 64),
                "prompt": ("prompt_sha256", "e" * 64),
            }[change]
            if change == "prompt":
                receipt = receipt["verdicts"][0]
            receipt[field] = replacement
            if change == "job-with-valid-digest":
                run.record["prompt_count_receipt_sha256"] = hashlib.sha256(
                    encode_document(receipt)
                ).hexdigest()
        await write(self, run, kind, document)

    with monkeypatch.context() as patch:
        patch.setattr(GenerationPipelineService, "_store_stage_document", alter)
        crashed = await crash(
            tmp_path,
            at="prepare",
            n=1,
            settings=settings,
            stages=CountStages(settings),
            submission=GenerationSubmission(prompt=raw, n=1, allow_cloud=True),
            service_kwargs={"corrector": StubCorrector(state="failed")},
        )
    ((generation, outcome),) = planned
    original_receipt = outcome.count_receipt
    assert original_receipt is not None
    assert original_receipt.reply_sha256 == reader.replies[0].sha256
    assert original_receipt.request_sha256 == reader.requests[0]["count_request_sha256"]
    data, artifact = crashed.store.read_artifact(crashed.job_id, "plan", 0)
    if change == "job-with-valid-digest":
        stored_receipt = json.loads(data)["prompt_counts"]
        assert stored_receipt["job_id"] != crashed.job_id
        assert (
            job_of(crashed).record["prompt_count_receipt_sha256"]
            == hashlib.sha256(encode_document(stored_receipt)).hexdigest()
        )

        restore = GenerationPipelineService._restore_plan
        restore_refusals: list[str] = []

        async def watch_restore(self: Any, job: Any, run: Any) -> Any:
            try:
                return await restore(self, job, run)
            except ResumeRefusedError as error:
                restore_refusals.append(error.reason)
                raise

        monkeypatch.setattr(GenerationPipelineService, "_restore_plan", watch_restore)
    if change == "file":
        modified = json.loads(data)
        modified["prompt_counts"]["reply_sha256"] = "a" * 64
        altered = json.dumps(
            modified, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        assert len(altered) == len(data)
        (crashed.store.artifact_root / artifact.relative_path).write_bytes(altered)

    corrector = StubCorrector(state="failed")
    service, second, _ = await restart(crashed, tmp_path, corrector=corrector)
    try:
        assert not second.calls.get("plan")
        if change == "none":
            (handoff,) = corrector.calls
            assert handoff.count_receipt == original_receipt
            assert handoff.ledger.sha256 == outcome.ledger.sha256
            assert (
                correction_admission(
                    tmp_path,
                    replace(outcome, ledger=handoff.ledger, count_receipt=handoff.count_receipt),
                    generation,
                    stage,
                    planner_settings,
                    reader,
                )
                is None
            )
        else:
            if change == "job-with-valid-digest":
                assert restore_refusals == [PLAN_UNAVAILABLE]
            assert not corrector.calls
            assert job_of(crashed).reason_code == PLAN_UNAVAILABLE
        assert len(reader.requests) == 1
    finally:
        await service.aclose()


class _MultiTargetCountReaderDouble:
    """Labelled double that answers every ``count_targets`` entry matching its lookup table."""

    def __init__(self, quotes_by_noun: dict[str, tuple[str, int, str]]) -> None:
        self.quotes_by_noun = quotes_by_noun
        self.requests: list[dict[str, Any]] = []
        self.replies: list[NegationJudgeReply] = []

    def __call__(self, **call: Any) -> NegationJudgeReply:
        request = json.loads(call["user_text"])
        self.requests.append(request)
        reply: dict[str, Any] = {
            "request_sha256": request["request_sha256"],
            "verdicts": [{"id": item["id"], "verdict": "affirmed"} for item in request["segments"]]
            if "segments" in request
            else [
                {"keyword_id": item["keyword_id"], "verdict": "affirmed", "reason": "fixture"}
                for item in request.get("keywords", [])
            ],
        }
        if "count_targets" in request:
            counts: list[dict[str, Any]] = []
            for target in request["count_targets"]:
                assert "value" not in target
                match = next(
                    (
                        spec
                        for noun, spec in self.quotes_by_noun.items()
                        if noun in target["target_texts"]
                    ),
                    None,
                )
                reading = (
                    None
                    if match is None
                    else {
                        "basis": "total",
                        "value": match[1],
                        "unit": "single",
                        "quantity_quote": match[0],
                        "noun_quote": match[2],
                    }
                )
                counts.append({"count_id": target["count_id"], "reading": reading})
            reply.update(count_request_sha256=request["count_request_sha256"], counts=counts)
        content = json.dumps(reply)
        result = NegationJudgeReply(
            content, hashlib.sha256(content.encode()).hexdigest(), MODEL, MODEL
        )
        self.replies.append(result)
        return result


def _v6_row(excerpt: str, kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "segment": 0,
        "excerpt": excerpt,
        "kind": kind,
        "atomic": True,
        "change_kind": "attribute",
        "role": "final",
        "left_context": "",
        "right_context": "",
        "polarity": "affirmative",
        **fields,
    }


def _v6_payload(*rows: dict[str, Any]) -> dict[str, Any]:
    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "non_visual": [],
        "source_selectors": [],
        "requirements": list(rows),
    }


def _stage_for_payload(
    reader: Any, body: dict[str, Any]
) -> tuple[ProductionGenerationStages, RequirementPlannerSettings]:
    profile = _load(
        _composed(
            overlays=(
                GEN_FLOW,
                OVERLAY,
                "configs/overlays/planner-wire-v16.example.yaml",
            )
        )
    )
    planner_settings = profile.requirement_planner
    assert planner_settings is not None and planner_settings.wire_revision == "v16"
    assert profile.generation_pipeline is not None
    provider = ScriptedProvider(PlannerProviderKind.CLAUDE, [json.dumps(body)])
    provider.descriptor = provider.descriptor.model_copy(
        update={"provider_id": "claude", "model_id": MODEL}
    )
    planner = make_requirement_planner_service(
        primary=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=planner_settings.language_fields.max_quote_characters,
    )
    stage, _, _ = stages(settings=profile.generation_pipeline, planner=planner)
    stage._planner_settings = planner_settings
    stage._second_reader = reader
    stage._second_reader_identity = {"model_id": MODEL}
    return stage, planner_settings


def _prior_invocation(
    tmp_path: Path,
    outcome: PlanOutcome,
    generation: StageContext,
    *,
    allow_cloud: bool,
    deadline_monotonic: float | None,
) -> tuple[Any, Any]:
    ledger, raw = outcome.ledger, generation.submission.prompt
    job_id = generation.job_id
    base = _gate_invocation(tmp_path)
    request = base.request.model_copy(
        update={
            "original_prompt": raw,
            "policy": base.request.policy.model_copy(update={"allow_cloud": allow_cloud}),
        }
    )
    envelope = generation_prompt_envelope(job_id, PromptRole.ORIGINAL, raw)
    prior = PriorGenerationMaterial(
        ledger,
        ledger.sha256,
        FrozenBundleInput(None, "generation_retrieval", job_id, envelope.sha256),
        count_receipt=outcome.count_receipt,
    )
    invocation = replace(
        base,
        request=request,
        planning=base.planning.model_copy(
            update={"original_prompt": envelope, "allow_cloud": allow_cloud}
        ),
        audit=replace(base.audit, request=request),
        prior=prior,
        deadline_monotonic=deadline_monotonic,
    )
    return invocation, ledger


@pytest.mark.asyncio
async def test_prior_count_receipt_covering_placement_reuses_and_model_mismatch_refuses(
    tmp_path: Path,
) -> None:
    reader = GenerationReaderDouble(4)
    stage, planner_settings = _stage_for_payload(reader, gen_prompt()[1])
    raw, _ = gen_prompt()
    generation = replace(
        context(raw), submission=replace(context(raw).submission, allow_cloud=True)
    )
    outcome = await stage.plan(generation)
    assert outcome.count_receipt is not None
    assert len(reader.requests) == 1

    invocation, ledger = _prior_invocation(
        tmp_path, outcome, generation, allow_cloud=True, deadline_monotonic=time.monotonic() + 60.0
    )
    anchor = next(
        i for i, row in enumerate(ledger.requirements) if row.text == "an empty parking lot"
    )
    indices = tuple(i for i in range(len(ledger.requirements)) if i != anchor)
    proposals = {
        i: EditProposal("add_missing_object", "orange traffic cones", EditOperationKind.ADD, "Add.")
        for i in indices
    }

    auditor = RequirementAuditCoordinator(
        planner=stage._planner,
        auditor=ScriptedAuditor(mode="no_op"),
        count_reader=reader,
        count_reader_identity={"model_id": MODEL},
        count_reader_settings=planner_settings,
    )
    reused = auditor._read_edit_counts(invocation, ledger, indices, proposals, True)
    assert reused is not None
    assert len(reader.requests) == 1
    assert reused.verdicts == outcome.count_receipt.verdicts
    assert reused.count_request_sha256 == outcome.count_receipt.request_sha256
    assert reused.reply_sha256 == outcome.count_receipt.reply_sha256

    mismatched_auditor = RequirementAuditCoordinator(
        planner=stage._planner,
        auditor=ScriptedAuditor(mode="no_op"),
        count_reader=reader,
        count_reader_identity={"model_id": "other-reader-model"},
        count_reader_settings=planner_settings,
    )
    assert (
        mismatched_auditor._read_edit_counts(invocation, ledger, indices, proposals, True) is None
    )
    assert len(reader.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["none_receipt", "missing_placement"])
async def test_prior_uncovered_placement_invokes_count_reader_and_binds(
    tmp_path: Path, scenario: str
) -> None:
    if scenario == "none_receipt":
        raw = "Two orange traffic cones in an empty parking lot."
        body = _v6_payload(
            _v6_row("Two orange traffic cones", "entity", plain_noun_phrase=True),
            _v6_row("an empty parking lot", "entity", plain_noun_phrase=True),
            _v6_row(
                "in",
                "relation",
                depends_on=[0, 1],
                negative_target="none",
                relation_type="in",
                relation_anchor=1,
                left_context="cones ",
                right_context=" an empty",
            ),
        )
        reader = _MultiTargetCountReaderDouble(
            {"Two orange traffic cones": ("Two", 2, "orange traffic cones")}
        )
        expected_gen_calls = 1
        expected_calls = 2
        expected_target_text = "Two orange traffic cones"
        expected_anchor_text = "an empty parking lot"
        placement_span = "Two orange traffic cones"
        placement_value = 2
    else:
        raw = (
            "Exactly four orange traffic cones on an empty parking lot. "
            "Two red mugs in a wooden crate."
        )
        body = _v6_payload(
            _v6_row("orange traffic cones", "entity", segment=0, plain_noun_phrase=True),
            _v6_row("an empty parking lot", "entity", segment=0, plain_noun_phrase=True),
            _v6_row(
                "Exactly four orange traffic cones",
                "count",
                segment=0,
                depends_on=[0],
                negative_target="none",
                count_basis="total",
                count_value=4,
                count_unit="single",
                count_quote="four",
                count_noun_quote="orange traffic cones",
            ),
            _v6_row(
                "on",
                "relation",
                segment=0,
                depends_on=[0, 1],
                negative_target="none",
                relation_type="on",
                relation_anchor=1,
                left_context="cones ",
                right_context=" an empty",
            ),
            _v6_row("Two red mugs", "entity", segment=1, plain_noun_phrase=True),
            _v6_row("a wooden crate", "entity", segment=1, plain_noun_phrase=True),
            _v6_row(
                "in",
                "relation",
                segment=1,
                depends_on=[4, 5],
                negative_target="none",
                relation_type="in",
                relation_anchor=5,
                left_context="mugs ",
                right_context=" a wooden",
            ),
        )
        reader = _MultiTargetCountReaderDouble(
            {
                "orange traffic cones": ("four", 4, "orange traffic cones"),
                "Two red mugs": ("Two", 2, "red mugs"),
            }
        )
        expected_gen_calls = 1
        expected_calls = 2
        expected_target_text = "Two red mugs"
        expected_anchor_text = "a wooden crate"
        placement_span = "Two red mugs"
        placement_value = 2

    stage, planner_settings = _stage_for_payload(reader, body)
    generation = replace(
        context(raw), submission=replace(context(raw).submission, allow_cloud=True)
    )
    outcome = await stage.plan(generation)
    assert outcome.ledger_trusted
    assert len(reader.requests) == expected_gen_calls
    if scenario == "none_receipt":
        assert outcome.count_receipt is None
        assert "count_targets" not in reader.requests[0]
    else:
        assert outcome.count_receipt is not None
        assert len(outcome.count_receipt.verdicts) == 1
        assert "count_targets" in reader.requests[0]

    invocation, ledger = _prior_invocation(
        tmp_path, outcome, generation, allow_cloud=True, deadline_monotonic=time.monotonic() + 60.0
    )
    target_idx = next(
        i for i, row in enumerate(ledger.requirements) if row.text == expected_target_text
    )
    anchor_idx = next(
        i for i, row in enumerate(ledger.requirements) if row.text == expected_anchor_text
    )
    relation_idx = next(
        i
        for i, row in enumerate(ledger.requirements)
        if row.kind is RequirementKind.RELATION
        and target_idx
        in tuple(
            ledger.requirements.index(next(r for r in ledger.requirements if r.id == dep))
            for dep in row.depends_on
        )
    )
    indices = (target_idx, relation_idx)
    proposals = {
        idx: EditProposal(
            "add_missing_object", expected_target_text, EditOperationKind.ADD, "Add target."
        )
        for idx in indices
    }
    observations = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in indices else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in indices else ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=observations,
        proposals=proposals,
        policy=invocation.request.policy.model_copy(
            update={"placement_approval": "review_required"}
        ),
        limits=LIMITS,
    )
    assert not grouped.failures, grouped
    (group,) = grouped.groups

    auditor = RequirementAuditCoordinator(
        planner=stage._planner,
        auditor=ScriptedAuditor(mode="no_op"),
        count_reader=reader,
        count_reader_identity={"model_id": MODEL},
        count_reader_settings=planner_settings,
    )
    review = auditor._read_edit_counts(invocation, ledger, indices, proposals, True)
    assert review is not None
    assert len(reader.requests) == expected_calls
    assert review.count_request_sha256 == reader.requests[-1]["count_request_sha256"]
    assert review.reply_sha256 == reader.replies[-1].sha256
    target_row_id = ledger.requirements[target_idx].id
    assert any(item.target_ids == (target_row_id,) for item in review.verdicts)
    bound_receipt = CountReaderReceipt(
        invocation.request.request_id,
        ledger.sha256,
        review.count_request_sha256,
        review.reply_sha256,
        review.model_id,
        review.verdicts,
    )
    authority = bound_receipt.audit_authority(invocation.request.request_id, "f" * 64)
    assert authority.reader_request_sha256 == reader.requests[-1]["count_request_sha256"]
    assert authority.reader_reply_sha256 == reader.replies[-1].sha256

    host = (0.05, 0.25, 0.95, 0.9)
    other_keep = [idx for idx in group.visible_keep_indices if idx != anchor_idx]
    keep_boxes: dict[int, tuple[tuple[float, float, float, float], ...]] = {
        anchor_idx: (host,),
        **{
            idx: ((0.02 + 0.22 * slot, 0.02, 0.18 + 0.22 * slot, 0.12),)
            for slot, idx in enumerate(other_keep)
        },
    }
    reply = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=PlacementAnchor(expected_anchor_text, ledger.requirements[relation_idx].text, host),
        anchor_keep_index=anchor_idx,
        keep_boxes=keep_boxes,
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=tuple(
            (0.15 + 0.2 * slot, 0.5, 0.25 + 0.2 * slot, 0.65) for slot in range(placement_value)
        ),
        status="proposed",
        reading=CountReading(CountForm.TOTAL, placement_value, placement_span),
    )
    decision = validate_placement(
        ledger,
        group,
        reply,
        LIMITS,
        original_prompt=raw,
        count_verdicts=review.verdicts,
    )
    assert decision.code is None


@pytest.mark.asyncio
async def test_prior_count_fallback_fails_closed_on_cloud_refusal_and_deadline(
    tmp_path: Path,
) -> None:
    raw = "Two orange traffic cones in an empty parking lot."
    body = _v6_payload(
        _v6_row("Two orange traffic cones", "entity", plain_noun_phrase=True),
        _v6_row("an empty parking lot", "entity", plain_noun_phrase=True),
        _v6_row(
            "in",
            "relation",
            depends_on=[0, 1],
            negative_target="none",
            relation_type="in",
            relation_anchor=1,
            left_context="cones ",
            right_context=" an empty",
        ),
    )
    noop_reader = _MultiTargetCountReaderDouble({})
    stage, planner_settings = _stage_for_payload(noop_reader, body)
    generation = replace(
        context(raw), submission=replace(context(raw).submission, allow_cloud=False)
    )
    outcome = await stage.plan(generation)
    assert outcome.count_receipt is None

    client_calls = 0

    class RecordingCloudClient:
        def request_validated(self, **_kwargs: Any) -> Any:
            nonlocal client_calls
            client_calls += 1
            raw_reply = OwnedRawResponse(
                content="{}",
                sha256="0" * 64,
                model=MODEL,
                model_identity=MODEL,
                provider_id=PROVIDER_CLAUDE,
                stage="reader",
                owner_run_id="gate-job",
            )
            return type("Result", (), {"raw_responses": (raw_reply,)})()

    @contextmanager
    def client_context() -> Iterator[RecordingCloudClient]:
        yield RecordingCloudClient()

    cloud_judge = reader_judge(PROVIDER_CLAUDE, client_context, profile_allow_cloud=True)
    auditor = RequirementAuditCoordinator(
        planner=stage._planner,
        auditor=ScriptedAuditor(mode="no_op"),
        count_reader=cloud_judge,
        count_reader_identity={"model_id": MODEL},
        count_reader_settings=planner_settings,
    )
    ledger = outcome.ledger
    target_idx = next(
        i for i, row in enumerate(ledger.requirements) if row.text == "Two orange traffic cones"
    )
    anchor_idx = next(
        i for i, row in enumerate(ledger.requirements) if row.text == "an empty parking lot"
    )
    relation_idx = next(
        i for i, row in enumerate(ledger.requirements) if row.kind is RequirementKind.RELATION
    )
    indices = (target_idx, relation_idx)
    proposals = {
        idx: EditProposal(
            "add_missing_object", "Two orange traffic cones", EditOperationKind.ADD, "Add cones."
        )
        for idx in indices
    }

    cloud_denied, _ = _prior_invocation(
        tmp_path,
        outcome,
        generation,
        allow_cloud=False,
        deadline_monotonic=time.monotonic() + 60.0,
    )
    review = auditor._read_edit_counts(cloud_denied, ledger, indices, proposals, True)
    assert client_calls == 0
    assert review is not None
    assert review.verdicts == ()
    assert review.count_request_sha256 is None and review.reply_sha256 is None
    assert "vlm_reader_cloud_not_allowed" in review.rejection_codes

    observations = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in indices else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED if i in indices else ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=observations,
        proposals=proposals,
        policy=cloud_denied.request.policy.model_copy(
            update={"placement_approval": "review_required"}
        ),
        limits=LIMITS,
    )
    assert not grouped.failures, grouped
    (group,) = grouped.groups
    host = (0.05, 0.25, 0.95, 0.9)
    refused_decision = validate_placement(
        ledger,
        group,
        PlacementReply(
            visible_count=0,
            existing_boxes=(),
            anchor=PlacementAnchor("an empty parking lot", "in", host),
            anchor_keep_index=anchor_idx,
            keep_boxes={anchor_idx: (host,)},
            scene_boxes=(),
            forbidden_conflict=None,
            new_boxes=((0.15, 0.5, 0.25, 0.65), (0.35, 0.5, 0.45, 0.65)),
            status="proposed",
            reading=CountReading(CountForm.TOTAL, 2, "Two orange traffic cones"),
        ),
        LIMITS,
        original_prompt=raw,
        count_verdicts=review.verdicts,
    )
    assert refused_decision.code is PlacementCode.COUNT_VERDICT_REQUIRED

    expired, _ = _prior_invocation(
        tmp_path,
        outcome,
        generation,
        allow_cloud=True,
        deadline_monotonic=time.monotonic() - 1.0,
    )
    assert auditor._read_edit_counts(expired, ledger, indices, proposals, True) is None
    assert client_calls == 0

    no_deadline, _ = _prior_invocation(
        tmp_path, outcome, generation, allow_cloud=True, deadline_monotonic=None
    )
    assert auditor._read_edit_counts(no_deadline, ledger, indices, proposals, True) is None
    assert client_calls == 0
