"""The edit gate with the merged VLM step: plan, verdicts, rewrite evidence (R3-MERGED-VLM M3a).

Pre-mortem attack classes 1, 4 and 6 on the edit path, and examples 1, 2, 8, 9 and 10 of the
catalogue. The planner provider of the gate is a double that fails the test if it is ever called,
so every plan here came from the merged call. Every reply comes from the labelled
``MergedVlmDouble``; nothing is live evidence of a model.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.merged_concept_evidence import EDIT_MERGED_REASONS, target_outcome
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_edit import (
    ADMITTED,
    NOT_ADMITTED,
    NOT_PRODUCED,
    MergedEditPlanner,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptKind,
    RequirementLedger,
)
from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    LEAK_SPAN,
    SUMMARY,
    TARGET,
    UNBOUND,
    ConceptSourceDouble,
    ReportingConceptSourceDouble,
    TransportDouble,
    fast_planning,
    oracle,
    service_for,
)
from tests.unit.test_auto_reference_stage import ScriptedAuditor as StageAuditor
from tests.unit.test_auto_reference_stage import _gate_invocation as stage_invocation
from tests.support.generation_polarity import stated_ledger
from tests.unit.test_auto_reference_stage import _gate_stage, _ServedPlanner
from tests.unit.test_correction_gate import ScriptedAuditor, UnusedQwenProvider

SOURCE = b"gate-source-bytes"
CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
PHO = RetrievedConcept("pho_bo", "Pho bo", "Beef noodle soup of Hanoi.")
AO = RetrievedConcept("ao_ngu_than_nam", "Ao ngu than", "A five-panel tunic.")
KHAN = RetrievedConcept("khan_dong", "Khan dong", "A turban-like headdress.")


def _plan(*spans: str) -> dict[str, Any]:
    return {
        "requirements": [{"segment": 0, "excerpt": span, "kind": "entity"} for span in spans],
        "non_visual": [],
    }


def _invocation(
    tmp_path: Path, text: str, fmt: PromptFormat = PromptFormat.NATURAL_LANGUAGE
) -> CorrectionGateInvocation:
    digest = hashlib.sha256(SOURCE).hexdigest()
    request = CorrectionRequest(
        request_id="gate-job",
        original_prompt=text,
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=digest,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(preservation_mode="pixel_exact", max_extra_vlm_calls=0),
        provider_profile_id="test-profile",
        output_dir="runs/gate-job",
        upstream_metadata={"fixture": "merged-gate"},
    )
    path = tmp_path / "source.png"
    path.write_bytes(SOURCE)
    attachment = LocalImageAttachment(
        ImageManifestEntry(label="SOURCE", image_id="source-1", sha256=digest, width=8, height=8),
        path,
    )
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=fmt,
    )
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        source_image=PlannerImage(
            image_id="source-1",
            sha256=digest,
            media_type="image/png",
            width=8,
            height=8,
            data=SOURCE,
        ),
    )
    return CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request, source_image=attachment, change_kind_ceiling=UNGATED_CHANGE_KINDS
        ),
    )


def _base_planner() -> Any:
    return make_requirement_planner_service(
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        qwen=UnusedQwenProvider(),
        primary_repair_attempts=0,
        max_attempts=4,
    )


def merged_gate(
    auditor: Any,
    transport: TransportDouble,
    *,
    concepts: tuple[RetrievedConcept, ...] = (),
    source: ConceptSourceDouble | None = None,
    stage: AutoReferenceStage | None = None,
    planning: Any = None,
    candidate_check: Any = "structured_only",
    **updates: Any,
) -> tuple[RequirementAuditCoordinator, MergedEditPlanner, ConceptSourceDouble]:
    service = service_for(
        transport,
        planning=planning or fast_planning(),
        **{**FAST, "candidate_check": candidate_check, **updates},
    )
    source = source or ConceptSourceDouble(concepts)
    step = MergedEditPlanner(
        service=service,
        concepts=source,
        target=TARGET,
        leak_min_span_bytes=LEAK_SPAN,
        candidate_check=candidate_check,
    )
    # With an automatic-reference stage the planning double states the checked polarity record a
    # served planner would (``stated_ledger``): the caller-typed structured ledger earns no
    # keyword authority (decisions 576, 589). The merged step replaces the planner call, so the
    # statement is applied to its plan. Labelled double, never live evidence.
    planner = _base_planner() if stage is None else _ServedPlanner(_base_planner())
    if stage is not None:
        plan = step.plan

        async def stated_plan(planning: Any) -> Any:
            found = await plan(planning)
            ledger = stated_ledger(found.planning.ledger)
            planning_result = found.planning.model_copy(update={"ledger": ledger})
            return dataclasses.replace(found, planning=planning_result)

        step.plan = stated_plan  # type: ignore[method-assign]
    gate = RequirementAuditCoordinator(
        planner=planner, auditor=auditor, auto_references=stage, merged=step
    )
    return gate, step, source


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# ----------------------------------------------------------------------------- the merged plan


def test_the_merged_plan_replaces_the_planner_call_and_binds_the_audit(tmp_path: Path) -> None:
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}))
    auditor = ScriptedAuditor(mode="no_op")
    gate, _step, source = merged_gate(auditor, transport, concepts=(CAT,))

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    # The planner provider double raises if called: this plan is the merged call's.
    assert outcome.status is PreEditorStatus.NO_OP and auditor.calls == 1
    assert outcome.ledger is not None and outcome.ledger.status is LedgerStatus.COMPLETE
    assert auditor.bound_ledgers[0].sha256 == outcome.ledger.sha256
    assert transport.attempts == [PlannerAttemptKind.NORMAL] and transport.owners == ["gate-job"]
    assert transport.rendered[0].request.mode == "edit"
    assert transport.rendered[0].include_source_image is True
    assert source.calls == ["gate-job"]
    assert outcome.merged_seconds is not None and outcome.merged_seconds >= 0


def test_a_natural_language_rewrite_is_not_admitted_and_the_plan_stands(
    tmp_path: Path,
) -> None:
    rewrite = "A bold red cat sitting on a golden throne"
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}, prompt=rewrite))
    auditor = ScriptedAuditor(mode="no_op")
    gate, _step, _source = merged_gate(auditor, transport, concepts=(CAT,))

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == NOT_ADMITTED
    assert evidence.reason == "candidate_ledger_structured_incomplete"
    assert evidence.prompt_sha256 == hashlib.sha256(rewrite.encode()).hexdigest()
    # The text is not part of any outcome field (it is digest-bound in the stored reply only).
    assert "golden throne" not in outcome.model_dump_json()
    assert all("golden" not in str(bound) for bound in auditor.bound_ledgers)


def test_an_equivalent_structured_rewrite_is_admitted_on_an_outcome_without_a_bundle(
    tmp_path: Path,
) -> None:
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}, prompt="entity:cat"))
    gate, _step, _source = merged_gate(ScriptedAuditor(mode="no_op"), transport, concepts=(CAT,))

    outcome = _run(gate.run(_invocation(tmp_path, "entity:cat", PromptFormat.TAGS)))

    # A no-op outcome has no review bundle, so the rewrite is admitted but bound nowhere.
    evidence = outcome.merged_edit_rewrite
    assert evidence is not None and evidence.status == ADMITTED
    assert evidence.reason == "preservation_proven"


def test_mode_off_gate_has_no_merged_fields(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _coordinator, _gate_invocation

    outcome = _run(_coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path)))

    assert outcome.merged_edit_rewrite is None and outcome.merged_seconds is None
    assert "merged_edit_rewrite" not in outcome.model_dump(mode="json")
    assert "merged_seconds" not in outcome.model_dump(mode="json")


def test_gate_observation_seconds_excluded_from_evidence_digests(tmp_path: Path) -> None:
    def served(delay: float) -> Any:
        transport = TransportDouble(default=oracle({"cat_c": "wanted"}), delay=delay)
        gate, _step, _source = merged_gate(
            ScriptedAuditor(mode="no_op"), transport, concepts=(CAT,)
        )
        return _run(gate.run(_invocation(tmp_path, "a red cat")))

    quick, slow = served(0.0), served(0.15)

    assert quick.merged_seconds is not None and slow.merged_seconds is not None
    assert slow.merged_seconds - quick.merged_seconds >= 0.1
    # The duration is an observation: no digest, field or serialisation of the outcome sees it.
    assert quick.model_dump_json() == slow.model_dump_json()
    assert quick.ledger is not None and slow.ledger is not None
    assert quick.ledger.sha256 == slow.ledger.sha256


# ----------------------------------------------------------------------------- failure meaning


@pytest.mark.parametrize(
    ("script", "detail"),
    [
        (MergedVlmDouble.outage(), "provider_failure"),
        (oracle({"cat_c": "wanted"}, plan=_plan("a purple elephant")), "plan_untrusted"),
        (MergedVlmDouble.malformed({"cat_c": "wanted"}, "not_json"), "not_json"),
        (RuntimeError("CUDA out of memory"), "provider_failure"),
    ],
)
def test_plan_required_failure_causes_planner_incomplete_block(
    tmp_path: Path, script: Any, detail: str
) -> None:
    auditor = ScriptedAuditor(mode="no_op")
    gate, _step, _source = merged_gate(auditor, TransportDouble(default=script), concepts=(CAT,))

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("planner_incomplete", f"merged_vlm_unavailable:{detail}")
    assert auditor.calls == 0 and outcome.review_bundle is None
    assert outcome.ledger is not None and outcome.ledger.status is not LedgerStatus.COMPLETE
    assert "CUDA" not in outcome.model_dump_json()


def test_a_concept_answer_without_an_identity_blocks_the_plan_whatever_the_ledger(
    tmp_path: Path,
) -> None:
    def served(source: ConceptSourceDouble) -> Any:
        auditor = ScriptedAuditor(mode="no_op")
        transport = TransportDouble(default=oracle({"cat_c": "wanted"}))
        gate, _step, _source = merged_gate(auditor, transport, source=source)
        return auditor, _run(gate.run(_invocation(tmp_path, "a red cat")))

    # The merged call succeeds and the ledger is trusted; only the concept identity differs.
    _, bound = served(ReportingConceptSourceDouble((), summary=SUMMARY))
    assert "planner_incomplete" not in bound.reason_codes

    auditor, unbound = served(ReportingConceptSourceDouble((), summary=UNBOUND))
    assert unbound.status is PreEditorStatus.NEEDS_REVIEW
    assert unbound.reason_codes == ("planner_incomplete", "merged_vlm_unavailable:identity_unbound")
    assert auditor.calls == 0 and unbound.review_bundle is None


def test_structured_trusted_failure_preserves_plan_and_caps_references(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, raw=0.9)
    ledger_binding = lambda ledger: {"cat_c": (ledger.requirements[0].id,)}  # noqa: E731
    source = ConceptSourceDouble((CAT,), edit_binding=ledger_binding)
    transport = TransportDouble(default=MergedVlmDouble.outage())
    gate, _step, _src = merged_gate(
        StageAuditor(mode="no_op"), transport, source=source, stage=harness.stage
    )

    outcome = _run(gate.run(stage_invocation(tmp_path)))

    # The structured ledger was already trusted: the audit ran, the plan stands, no review block.
    assert "planner_incomplete" not in outcome.reason_codes
    assert outcome.ledger is not None and outcome.ledger.status is LedgerStatus.COMPLETE
    assert outcome.merged_edit_rewrite is not None
    assert outcome.merged_edit_rewrite.status == NOT_PRODUCED
    evidence = outcome.auto_references
    assert evidence is not None and evidence.merged_concepts is not None
    assert evidence.merged_concepts.status == "unavailable"
    assert {(k.decision, k.decision_reason) for k in evidence.keywords} == {
        ("text_only", "merged_vlm_unavailable")
    }
    assert "auto_reference_merged_vlm_unavailable" in evidence.cap_reasons
    # Never a clean pass: the unavailable call is a cap.
    assert outcome.status is not PreEditorStatus.NO_OP or evidence.cap_reasons
    assert harness.judge.calls == []


def test_an_excluded_concept_reaches_the_stage_and_drops_the_reference(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, raw=0.9)
    source = ConceptSourceDouble(
        (CAT,),
        edit_binding=lambda ledger: {"cat_c": (ledger.requirements[0].id,)},
        rule_net={"cat_c": "vetoed_mention"},
    )
    seen: list[Any] = []
    run = harness.stage.run

    def spy(**kwargs: Any) -> Any:
        seen.append(kwargs.get("merged"))
        return run(**kwargs)

    harness.stage.run = spy  # type: ignore[method-assign]
    transport = TransportDouble(default=oracle({"cat_c": "excluded"}))
    gate, _step, _src = merged_gate(
        StageAuditor(mode="no_op"), transport, source=source, stage=harness.stage
    )

    outcome = _run(gate.run(stage_invocation(tmp_path)))

    assert len(seen) == 1 and seen[0] is not None
    evidence = outcome.auto_references
    assert evidence is not None and evidence.merged_concepts is not None
    (row,) = evidence.merged_concepts.rows
    assert row.concept_id == "cat_c" and row.keep is False
    assert [k.decision for k in evidence.keywords] == ["no_reference"]
    assert harness.judge.calls == []


def test_a_kept_concept_is_audited_as_without_the_merged_step(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, raw=0.9)
    source = ConceptSourceDouble(
        (CAT,), edit_binding=lambda ledger: {"cat_c": (ledger.requirements[0].id,)}
    )
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}))
    gate, _step, _src = merged_gate(
        StageAuditor(mode="no_op"), transport, source=source, stage=harness.stage
    )

    outcome = _run(gate.run(stage_invocation(tmp_path)))

    evidence = outcome.auto_references
    assert evidence is not None and evidence.merged_concepts is not None
    assert [row.keep for row in evidence.merged_concepts.rows] == [True]
    # The gate fixture's source is not auditable (outside runs/), as in the unmerged tests.
    assert "auto_reference_merged_vlm_unavailable" not in evidence.cap_reasons
    assert evidence.keywords[0].decision_reason not in EDIT_MERGED_REASONS


# ----------------------------------------------------------------------------- refused requests


def test_a_request_the_contract_refuses_is_a_closed_block_before_any_model_call(
    tmp_path: Path,
) -> None:
    many = tuple(RetrievedConcept(f"c{index}", f"Concept {index}") for index in range(9))
    transport = TransportDouble(default=oracle({}))
    auditor = ScriptedAuditor(mode="no_op")
    gate, step, _source = merged_gate(auditor, transport, concepts=many)

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    assert outcome.reason_codes == (
        "planner_execution_failed",
        "merged_vlm_unavailable:request_refused",
    )
    assert transport.attempts == [] and auditor.calls == 0
    assert step.service.snapshot().admitted == 0


def test_a_concept_source_defect_is_a_closed_block_without_its_text(tmp_path: Path) -> None:
    class Broken(ConceptSourceDouble):
        async def concepts(self, **_kwargs: Any) -> Any:
            raise RuntimeError("secret-knowledge-host.internal refused")

    gate, _step, _source = merged_gate(
        ScriptedAuditor(mode="no_op"),
        TransportDouble(default=oracle({})),
        source=Broken(),
    )

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    assert outcome.reason_codes == (
        "planner_execution_failed",
        "merged_vlm_unavailable:execution_failed",
    )
    assert "secret-knowledge-host" not in outcome.model_dump_json()


def test_a_full_queue_is_a_closed_busy_block_and_frees_its_slot(tmp_path: Path) -> None:
    async def scenario() -> list[Any]:
        transport = TransportDouble(default=oracle({"cat_c": "wanted"}), delay=0.15)
        gate, step, _source = merged_gate(
            ScriptedAuditor(mode="no_op"),
            transport,
            concepts=(CAT,),
            planning=fast_planning(max_concurrent_requests=1, max_queue_depth=0),
            local_timeout_seconds=2.0,
        )
        first = asyncio.create_task(gate.run(_invocation(tmp_path, "a red cat")))
        await asyncio.sleep(0.05)
        busy = await gate.run(_invocation(tmp_path, "a red cat"))
        done = await first
        again = await gate.run(_invocation(tmp_path, "a red cat"))
        assert step.service.snapshot().active == 0
        return [done, busy, again]

    done, busy, again = _run(scenario())

    assert done.status is PreEditorStatus.NO_OP and again.status is PreEditorStatus.NO_OP
    assert busy.reason_codes == ("planner_execution_failed", "merged_vlm_unavailable:busy")


# ----------------------------------------------------------------------------- examples 1, 2, 8


def _example(
    tmp_path: Path,
    text: str,
    spans: tuple[str, ...],
    concepts: tuple[RetrievedConcept, ...],
    gold: dict[str, str],
    owners: dict[str, str],
    rule_net: dict[str, str] | None = None,
) -> tuple[Any, Any, RequirementLedger]:
    """Run the gate, then build the concept input the reference stage would receive."""

    def binding(ledger: RequirementLedger) -> dict[str, tuple[str, ...]]:
        found: dict[str, tuple[str, ...]] = {}
        for concept_id, word in owners.items():
            found[concept_id] = tuple(
                item.id for item in ledger.requirements if word in item.source.excerpt
            )
        return found

    source = ConceptSourceDouble(concepts, edit_binding=binding, rule_net=rule_net or {})
    transport = TransportDouble(default=oracle(gold, plan=_plan(*spans)))
    auditor = ScriptedAuditor(mode="no_op")
    gate, step, _src = merged_gate(auditor, transport, source=source)
    outcome = _run(gate.run(_invocation(tmp_path, text)))
    # The one-requirement audit double finds the other items missing; only the plan matters here.
    assert outcome.ledger is not None and outcome.ledger.status is LedgerStatus.COMPLETE
    assert "planner_incomplete" not in outcome.reason_codes
    plan = _run(step.plan(_invocation(tmp_path, text).planning))
    return step.concept_input(plan, outcome.ledger), outcome, outcome.ledger


def test_example_1_edit_vietnamese_control_keeps_the_reference(tmp_path: Path) -> None:
    merged_input, _outcome, ledger = _example(
        tmp_path,
        "Cho bé cầm một tô phở",
        ("Cho bé", "cầm", "một tô phở"),
        (PHO,),
        {"pho_bo": "wanted"},
        {"pho_bo": "phở"},
    )

    (target,) = merged_input.evidence.rows[0].bound
    assert target_outcome(target, merged_input.evidence) == "keep"
    assert "phở" in next(i for i in ledger.requirements if i.id == target).source.excerpt


def test_example_2_edit_vietnamese_negation_drops_the_turban_and_keeps_the_tunic(
    tmp_path: Path,
) -> None:
    text = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"
    merged_input, _outcome, ledger = _example(
        tmp_path,
        text,
        ("Cho bé", "mặc áo ngũ thân", "nhưng không đội", "khăn đóng"),
        (AO, KHAN),
        {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded"},
        {"ao_ngu_than_nam": "áo ngũ thân", "khan_dong": "khăn đóng"},
        rule_net={"khan_dong": "vetoed_mention"},
    )

    rows = {row.concept_id: row for row in merged_input.evidence.rows}
    assert rows["ao_ngu_than_nam"].keep is True
    assert rows["khan_dong"].keep is False
    assert rows["khan_dong"].drop_code == "both_excluded"
    (turban,) = rows["khan_dong"].bound
    assert target_outcome(turban, merged_input.evidence) == "excluded"
    assert ledger.status is LedgerStatus.COMPLETE


def test_example_8_edit_messy_unaccented_text_is_dropped_by_the_vlm_when_the_rule_net_passes(
    tmp_path: Path,
) -> None:
    text = "Mot nguoi dan ong mac ao ngu than nhung ko doi khan dong"
    merged_input, _outcome, _ledger = _example(
        tmp_path,
        text,
        ("Mot nguoi dan ong", "mac ao ngu than", "nhung ko doi", "khan dong"),
        (AO, KHAN),
        {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded"},
        {"ao_ngu_than_nam": "ngu than", "khan_dong": "khan dong"},
        rule_net={},
    )

    rows = {row.concept_id: row for row in merged_input.evidence.rows}
    assert rows["khan_dong"].keep is False and rows["khan_dong"].vlm_verdict == "excluded"
    assert rows["khan_dong"].rule_reason is None
    assert rows["ao_ngu_than_nam"].keep is True
    # The merged verdict is recorded beside the silent rule net: the disagreement is evidence.
    assert rows["khan_dong"].drop_code == "vlm_excluded"


def test_example_9_untrusted_local_plan_ends_planner_incomplete_in_m3a(tmp_path: Path) -> None:
    text = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"
    transport = TransportDouble(default=oracle({}, plan=_plan("áo ngũ thân")))
    auditor = ScriptedAuditor(mode="no_op")
    gate, _step, _source = merged_gate(auditor, transport)

    outcome = _run(gate.run(_invocation(tmp_path, text)))

    # The Claude escalation is batch M4: here the local failure is the end of the step.
    assert outcome.reason_codes == ("planner_incomplete", "merged_vlm_unavailable:plan_untrusted")
    assert auditor.calls == 0 and transport.attempts == [PlannerAttemptKind.NORMAL]


def test_example_10_outage_ends_planner_incomplete_and_never_a_pass(tmp_path: Path) -> None:
    text = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"
    gate, _step, _source = merged_gate(
        ScriptedAuditor(mode="no_op"), TransportDouble(default=MergedVlmDouble.outage())
    )

    outcome = _run(gate.run(_invocation(tmp_path, text)))

    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("planner_incomplete", "merged_vlm_unavailable:provider_failure")


# ----------------------------------------------------------------------------- guards


def test_a_complete_ledger_with_untrusted_coverage_from_the_step_is_still_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The gate keeps its own check: it never takes a step's word for a trusted ledger.
    transport = TransportDouble(default=oracle({"cat_c": "wanted"}))
    auditor = ScriptedAuditor(mode="no_op")
    gate, step, _source = merged_gate(auditor, transport, concepts=(CAT,))
    real = step.plan

    async def forged(invocation: Any) -> Any:
        plan = await real(invocation)
        ledger = plan.planning.ledger.model_copy(
            update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
        )
        return dataclasses.replace(
            plan, planning=plan.planning.model_copy(update={"ledger": ledger})
        )

    monkeypatch.setattr(step, "plan", forged)

    outcome = _run(gate.run(_invocation(tmp_path, "a red cat")))

    assert outcome.reason_codes[0] == "planner_incomplete" and auditor.calls == 0


def test_the_gate_refuses_a_merged_step_that_is_not_the_merged_planner() -> None:
    with pytest.raises(TypeError, match="MergedEditPlanner"):
        RequirementAuditCoordinator(
            planner=_base_planner(),
            auditor=ScriptedAuditor(),
            merged=object(),  # type: ignore[arg-type]
        )
