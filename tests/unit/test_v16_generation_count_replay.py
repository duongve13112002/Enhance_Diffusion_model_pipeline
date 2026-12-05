"""Scripted gen-cnt-01 replay through the generation reader and correction gate."""

from __future__ import annotations

import hashlib
import json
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
from image_correction.requirement_planner import PlannerAttemptKind, PlannerProviderKind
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
