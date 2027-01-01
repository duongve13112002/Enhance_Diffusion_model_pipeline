"""Offline regression tests for free-region vote isolation and replay (R-261)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction import automatic_placement as ap
from image_correction.audit_plan import EditOperationKind
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    ConfiguredAuditIdentity,
    verify_audit_receipt,
)
from image_correction.audit_service import (
    UNGATED_CHANGE_KINDS,
    AuditInvocation,
    execution_audit_receipt,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoReferenceEvidence,
    canonical_sha256,
)
from image_correction.auto_reference_keywords import KeywordCandidate
from image_correction.auto_reference_stage import AutoReferenceStage, AutoReferenceStageResult
from image_correction.auto_reference_synthesis import (
    PlannedKeyword,
    SynthesisSettings,
    plan_placement_references,
)
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    RequirementAuditCoordinator,
)
from image_correction.language_fields import attach_language_record
from image_correction.observation_audit import (
    AnchorObservation,
    PlacementCode,
    PlacementDecision,
    PlacementGroup,
    PlacementLimits,
    _placement_keep_indices,
    _placement_negative_indices,
    capture_anchor_observation_evidence,
    observation_anchor_ids,
    parse_observations,
    parse_placement_reply,
    validate_placement,
    verify_anchor_observation_evidence,
)
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementKind,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerImage,
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from image_correction.reviewed_placement import PendingPlacementEvidence
from tests.config_factories import make_requirement_planner_service
from tests.integration.test_qwen_audit_service import request_and_source
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.free_region_fixtures import ANCHOR_BOX, ORIGINAL, SOURCE, planner_payload
from tests.support.model_text import clear_reader
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import prompt_envelope
from tests.unit import test_cloud_audit_features as cloud
from tests.unit import test_missing_object_placement as placement
from tests.unit.audit_provider_rig import PROVIDERS as SHARED_RIG_PROVIDERS
from tests.unit.audit_provider_rig import cloud_invocation, rename_replies
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.openai_audit_rig import openai_audit
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, placement_fixture
from tests.unit.test_automatic_add_selection import LIMITS as AUTO_LIMITS
from tests.unit.test_correction_gate import UnusedQwenProvider
from tests.unit.test_free_region_wire import observation_reply
from tests.unit.test_observation_audit import ScriptedTransport
from tests.unit.test_user_reference_audit import _with_samples

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]


def _providers() -> tuple[str, ...]:
    """The shared cloud rigs plus the OpenAI rig."""
    return (*SHARED_RIG_PROVIDERS, "openai")


OCCLUSION_CAP = 0.2
X01_BOX = (600, 520, 900, 700)
# Stored geometry of the live job X01: the two readings of the empty area overlap only 0.36.
X01_SOURCE_REGION = (440, 220, 960, 780)
X01_ANCHOR_REGION = (580, 450, 940, 880)
X01_NEW_BOX = (640, 560, 880, 780)
VOTE_LIMITS = replace(placement.LIMITS, max_occlusion_fraction=OCCLUSION_CAP)
type CloudReplay = tuple[
    dict[str, Any], Callable[[dict[str, Any]], ap.DerivedSelection], ConfiguredAuditIdentity, str
]


def test_worktree_import() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


@pytest.mark.parametrize("region_listed", [True, False])
def test_source_only_audit_and_automatic_replay_agree_on_x01_geometry(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    region_listed: bool,
) -> None:
    ledger, group, wire, _ = placement._vacant_region_case(relation_change_kind="object_add")
    if not region_listed:
        wire["keep"]["k0"]["boxes"] = []
    _, observed = observation_reply(ledger)
    subject = ledger.requirements[group.indices[0]]
    draft = {}
    for index, requirement in enumerate(ledger.requirements):
        if requirement.kind is RequirementKind.RELATION or requirement.id == subject.id:
            observed[f"r{index}"]["answer"] = "no - missing"
            draft[f"r{index}"] = {
                "requirement": requirement.text,
                "instruction": "Place the bowl in the requested position.",
                "action": "add_missing_object",
                "target": "bowl",
                "target_requirement_id": subject.id,
            }
    transport = ScriptedTransport([json.dumps(observed), json.dumps(draft), json.dumps(wire)])
    request, source = request_and_source(project_tmp, "free-region-x01")
    request = request.model_copy(
        update={
            "original_prompt": ORIGINAL.raw_content,
            "enhanced_prompt": None,
            "policy": placement.reviewed(max_extra_vlm_calls=1),
        }
    )
    execution = placement._service(
        project_tmp,
        transport,
        replace(
            placement.LIMITS,
            max_occlusion_fraction=0.2,
            automatic=True,
            planning_budget_seconds=120.0,
        ),
    ).audit(
        AuditInvocation(
            request=request,
            source_image=source,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
            trusted_requirement_ledger=ledger,
        )
    )
    assert len(transport.calls) == 3
    assert execution.review_reason_codes == (PlacementCode.NOT_PERMITTED.value,)
    proposal = execution.placement_proposal
    receipt = execution.qwen_live_receipt
    assert proposal is not None and receipt is not None and receipt.anchor_observation is not None
    evidence = PendingPlacementEvidence.from_execution(proposal)
    planning_bytes = json.dumps(
        {
            "status": "needs_review",
            "placement_receipt": receipt.model_dump(mode="json"),
        }
    ).encode()
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=None,
            requirement_planner=SimpleNamespace(
                audit_not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
            ),
        ),
        project_paths=ProjectPaths(project_tmp),
    )
    monkeypatch.setattr(
        "image_correction.automatic_placement.configured_audit_identity",
        lambda _: ConfiguredAuditIdentity("local", "local_live", receipt.model_id, 65_536),
    )
    replay = ap.verify_placement_anchor_source(
        resolved,
        request,
        ledger,
        evidence,
        receipt.plan_sha256,
        planning_bytes,
    )
    profile = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": 0.2}
    )
    derived = ap.derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=receipt.plan_sha256,
        planning=profile,
        guard=None,
        limits=AUTO_LIMITS,
        anchor_replay=replay,
    )
    assert derived.boxes == ((600, 520, 900, 700),)


def _x01_wire(wire: dict[str, Any], change: str = "none") -> None:
    """Give a placement reply the stored geometry of the live job, with one named change."""
    region = list(X01_ANCHOR_REGION)
    if change == "leaves_anchor_region":
        region[0] = X01_NEW_BOX[0] + 1
    wire["anchor"]["box"] = region
    wire["keep"]["k0"]["boxes"] = []
    wire["scene_objects"] = [{"name": "glass", "box": [114, 282, 402, 650]}]
    wire["new_boxes"] = [list(X01_NEW_BOX)]
    if change == "placement_physical":
        wire["anchor"]["role"] = "physical"


def added_object_case(
    project_tmp: Path, *, samples: int = 0, required: bool = True, x01: str | None = None
) -> tuple[AuditInvocation, list[str], PlacementLimits]:
    """One added-object job, its three scripted replies and its placement limits."""
    ledger, group, wire, _ = placement._vacant_region_case(relation_change_kind="object_add")
    _, observed = observation_reply(ledger)
    if x01 is not None:
        _x01_wire(wire, x01)
        row = next(item for item in observed.values() if "anchor_observation" in item)
        source_region = list(X01_SOURCE_REGION)
        if x01 == "leaves_source_region":
            source_region[3] = X01_NEW_BOX[3] - 1
        row["anchor_observation"] = (
            {"role": "occupied", "box_xyxy_1000": []}
            if x01 == "source_occupied"
            else {"role": "vacant_region", "box_xyxy_1000": source_region}
        )
    subject = ledger.requirements[group.indices[0]]
    draft: dict[str, Any] = {}
    for index, row in enumerate(ledger.requirements):
        if row.kind is RequirementKind.RELATION or row.id == subject.id:
            observed[f"r{index}"]["answer"] = "no - missing"
            draft[f"r{index}"] = {
                "requirement": row.text,
                "instruction": "Place the bowl in the requested position.",
                "action": "add_missing_object",
                "target": "bowl",
                "target_requirement_id": subject.id,
            }
    invoked = cloud._with(
        cloud_invocation(project_tmp),
        prompt=ORIGINAL.raw_content,
        ledger=ledger,
        policy=placement.reviewed(max_extra_vlm_calls=1),
    )
    invoked = replace(invoked, request=invoked.request.model_copy(update={"enhanced_prompt": None}))
    if samples:
        invoked = _with_samples(project_tmp, invoked, samples, required=required)
    replies = [json.dumps(observed), json.dumps(draft), json.dumps(wire)]
    return invoked, replies, replace(VOTE_LIMITS, automatic=True, planning_budget_seconds=120.0)


def _run_placement_gate(
    invoked: AuditInvocation,
    auditor: Any,
    stage_case: str,
) -> PreEditorOutcome:
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None

    class LedgerDouble(RequirementPlannerService):
        async def plan(
            self, invocation: RequirementPlanningInvocation
        ) -> RequirementPlanningResult:
            return RequirementPlanningResult(
                ledger=ledger, decision=PlannerServiceDecision.COMPLETE, fallback_used=False
            )

    class StageDouble(AutoReferenceStage):
        """Script reference-stage outcomes while the real gate writes the placement evidence."""

        def __init__(self) -> None:
            self.calls = 0
            self.error: Exception | None = None

        def run_for_placement(self, **kwargs: Any) -> AutoReferenceStageResult:
            self.calls += 1
            try:
                return self.result(**kwargs)
            except Exception as error:
                self.error = error
                raise

        def result(self, **kwargs: Any) -> AutoReferenceStageResult:
            proposal = kwargs["placement_proposal"]
            bundle_bytes = None
            blobs: dict[str, tuple[str, bytes]] = {}
            stage = AutoReferenceEvidence(
                schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
                trigger="on_vlm_mismatch",
                ledger_sha256=ledger.sha256,
                destination="local",
                keywords=(),
                excluded=(),
                audit_calls=0,
                cap_reasons=(),
            )
            if stage_case == "attachment":
                subject = next(
                    row for row in ledger.requirements if row.kind is RequirementKind.ENTITY
                )
                built = build_bundle(
                    [(subject.id, subject.text, [Ref("fixture-bowl")])],
                    job_id=invoked.request.request_id,
                    ledger_sha256=ledger.sha256,
                )
                bundle = built.bundle
                decision = plan_placement_references(
                    (
                        PlannedKeyword(
                            KeywordCandidate("K1", subject.id, subject.text, "request"),
                            "matched",
                            "absent",
                            "consistent",
                        ),
                    ),
                    proposal=proposal,
                    ledger=ledger,
                    request=invoked.request,
                    bundle=bundle,
                    settings=SynthesisSettings(
                        "on_vlm_mismatch", False, EditOperationKind.REPLACE, False
                    ),
                    context=kwargs["context"],
                    has_editor_entries=lambda requirement_id: any(
                        entry.requirement_id == requirement_id for entry in bundle.editor_projection
                    ),
                    placement_limits=None,
                    model_text_reader=clear_reader(),
                    model_writer=kwargs["model_writer"],
                    reference_roster=(invoked.request.source_sha256, *built.blobs),
                )
                assert decision.outcomes[0].decision == "reference_edit", decision.outcomes
                assert decision.model_text_reading is not None
                proposal = decision.proposal
                bundle_bytes = built.bundle_bytes
                blobs = {key: ("image/png", data) for key, data in built.blobs.items()}
                stage = AutoReferenceEvidence.model_validate(
                    {
                        **stage.model_dump(mode="python"),
                        "bundle_id": bundle.bundle_id,
                        "bundle_sha256": bundle.bundle_sha256,
                        "threshold_set_digest": bundle.threshold_set_digest,
                        "request_sha256": bundle.request_sha256,
                        "keywords": decision.outcomes,
                        "model_text_reading": decision.model_text_reading,
                    }
                )
            elif stage_case == "changed_proposal":
                proposal = proposal.model_copy(
                    update={
                        "edits": (proposal.edits[0].model_copy(update={"instruction": "Changed."}),)
                    }
                )
            return AutoReferenceStageResult(
                evidence=stage,
                plan=kwargs["stopped_plan"],
                bundle_bytes=bundle_bytes,
                blobs=blobs,
                placement_proposal=proposal,
                placement_answerers=kwargs["placement_answerers"],
            )

    request = invoked.request
    stage = StageDouble()
    coordinator = RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            LedgerDouble,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
        auto_references=stage,
    )
    outcome = asyncio.run(
        coordinator.run(
            CorrectionGateInvocation(
                request=request,
                planning=RequirementPlanningInvocation(
                    request_id=request.request_id,
                    allow_cloud=request.policy.allow_cloud,
                    original_prompt=ORIGINAL,
                    source_image=PlannerImage(
                        image_id=request.source_image_id,
                        sha256=request.source_sha256,
                        width=request.source_size.width,
                        height=request.source_size.height,
                        media_type="image/png",
                        data=Path(invoked.source_image.path).read_bytes(),
                    ),
                    edit_instruction=request.edit_instruction,
                ),
                audit=replace(invoked, trusted_requirement_ledger=None),
                deadline_monotonic=time.monotonic() + 120.0,
            )
        )
    )
    if stage.error is not None:
        raise stage.error
    assert stage.calls == int(outcome.placement_proposal is not None)
    return outcome


def _audited(
    provider: str,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    samples: int = 0,
    required: bool = True,
    x01: str | None = None,
    stage_case: str | None = None,
) -> SimpleNamespace:
    """One audit over scripted replies, and the replay of what it stored."""
    invoked, replies, limits = added_object_case(
        project_tmp, samples=samples, required=required, x01=x01
    )
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    if stage_case == "attachment":
        # The planner double explicitly marks the bowl as eligible for reference retrieval.
        fields = ledger.language_fields
        assert fields is not None
        subject = next(row for row in ledger.requirements if row.kind is RequirementKind.ENTITY)
        items = tuple(
            row.model_copy(update={"plain_noun_phrase": True})
            if (row.start, row.end) == (subject.source.start, subject.source.end)
            else row
            for row in fields.items
        )
        ledger = ledger.model_copy(
            update={"language_fields": fields.model_copy(update={"items": items})}
        )
        invoked = replace(invoked, trusted_requirement_ledger=ledger)
    if provider == "local":
        transport = ScriptedTransport(replies)
        auditor = placement._service(project_tmp, transport, limits)
        calls = transport.calls
        identity = ConfiguredAuditIdentity("local", "local_live", "qwen35-2b", 65_536)
    else:
        audit = (
            openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
            if provider == "openai"
            else cloud.build(provider, project_tmp, invoked, replies, placement=limits)
        )
        auditor = audit.service
        identity = cloud.identity(audit)

    def count_calls() -> int:
        return len(calls if provider == "local" else audit.sdk_calls())

    outcome = None
    execution = None
    if stage_case is None:
        execution = auditor.audit(invoked)
        if execution.placement_proposal is None:
            assert count_calls() == 3
            return SimpleNamespace(execution=execution)
        receipt = execution_audit_receipt(execution)
        evidence = PendingPlacementEvidence.from_execution(execution.placement_proposal)
    else:
        outcome = _run_placement_gate(invoked, auditor, stage_case)
        if outcome.placement_proposal is None:
            return SimpleNamespace(outcome=outcome)
        receipt = outcome.placement_receipt
        evidence = outcome.placement_proposal
    assert count_calls() == 3
    assert receipt is not None and receipt.anchor_observation is not None
    if provider != "local":
        assert isinstance(receipt, AuditExecutionReceiptV2)
        assert receipt.provider_id == provider
    assert evidence.anchor_observation_evidence is not None

    monkeypatch.setattr(ap, "configured_audit_identity", lambda _: identity)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=None
            if stage_case is None
            else SimpleNamespace(references=SimpleNamespace(mode="auto")),
            requirement_planner=SimpleNamespace(
                audit_not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
            ),
        ),
        project_paths=ProjectPaths(project_tmp),
    )
    planning = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": OCCLUSION_CAP}
    )

    def replay(raw: dict[str, Any]) -> ap.DerivedSelection:
        planning_bytes = json.dumps(raw).encode()
        stage = None
        current = evidence
        if outcome is not None:
            _, current, _, stage = ap.planning_inputs_with_references(planning_bytes)
            if stage is not None:
                ap._verify_auto_reference_placement_binding(
                    planning_bytes=planning_bytes,
                    request=invoked.request,
                    ledger=ledger,
                    stopped_plan_sha256=receipt.plan_sha256,
                    auto_references=stage,
                )
        anchor_replay = ap.verify_placement_anchor_source(
            resolved,
            invoked.request,
            ledger,
            current,
            receipt.plan_sha256,
            planning_bytes,
        )
        return ap.derive_selection(
            request=invoked.request,
            ledger=ledger,
            evidence=current,
            stopped_plan_sha256=receipt.plan_sha256,
            planning=planning,
            guard=TEST_GUARD if stage is not None else None,
            limits=AUTO_LIMITS,
            auto_references=stage,
            anchor_replay=anchor_replay,
        )

    raw = (
        {"status": "needs_review", "placement_receipt": receipt.model_dump(mode="json")}
        if outcome is None
        else json.loads(outcome.model_dump_json())
    )
    return SimpleNamespace(
        execution=execution,
        raw=raw,
        replay=replay,
        identity=identity,
        request=invoked.request,
        outcome=outcome,
    )


@pytest.fixture(params=_providers())
def cloud_replay(
    request: pytest.FixtureRequest, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> CloudReplay:
    case = _audited(request.param, project_tmp, monkeypatch)
    return case.raw, case.replay, case.identity, case.request.output_dir


# ``None``: the job has no user reference. ``False``: optional samples, which are never compared.
@pytest.mark.parametrize("required", [None, True, False])
@pytest.mark.parametrize("provider", ["local", *_providers()])
def test_live_x01_shapes_pass_audit_and_replay_with_and_without_a_user_reference(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, required: bool | None
) -> None:
    case = _audited(
        provider,
        project_tmp,
        monkeypatch,
        samples=0 if required is None else 1,
        required=required is not False,
        x01="none",
    )
    contracts: list[bool] = []
    verify = ap.verify_anchor_observation_evidence

    def recorded(*args: Any, **kwargs: Any) -> Any:
        contracts.append(kwargs["reference_comparison"])
        return verify(*args, **kwargs)

    monkeypatch.setattr(ap, "verify_anchor_observation_evidence", recorded)
    derived = case.replay(case.raw)
    # Area 0.0528 and aspect 1.09 are also inside the automatic selection limits.
    assert derived.boxes == (X01_NEW_BOX,)
    assert contracts == [required is True]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("leaves_source_region", PlacementCode.RELATION_UNSATISFIED),
        ("leaves_anchor_region", PlacementCode.RELATION_UNSATISFIED),
        ("source_occupied", PlacementCode.OCCLUSION_EXCEEDED),
        ("placement_physical", PlacementCode.KEEP_EVIDENCE_MISSING),
    ],
)
@pytest.mark.parametrize("provider", ["local", *_providers()])
def test_a_compared_user_reference_does_not_replace_a_vote_or_the_containment(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    change: str,
    code: PlacementCode,
) -> None:
    case = _audited(provider, project_tmp, monkeypatch, samples=1, x01=change)
    assert case.execution.placement_proposal is None
    assert code.value in case.execution.review_reason_codes


@pytest.mark.parametrize("provider", _providers())
@pytest.mark.parametrize("undeclared", [False, True])
def test_replay_without_a_user_reference_refuses_a_receipt_that_shows_one(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, undeclared: bool
) -> None:
    case = _audited(provider, project_tmp, monkeypatch, x01="none")
    source = {
        "label": "SOURCE",
        "image_id": "source",
        **{f"{side}_sha256": case.request.source_sha256 for side in ("original", "transfer")},
        **{
            f"{side}_{size}": 64
            for side in ("original", "transfer")
            for size in ("bytes", "width", "height")
        },
    }
    digest = "a" * 64
    sample = source | {
        "label": f"REFERENCE:user-reference-{digest[:16]}",
        "image_id": f"user-reference-{digest[:16]}-image",
        "original_sha256": digest,
        "transfer_sha256": digest,
    }
    for call in case.raw["placement_receipt"]["calls"]:
        shown = [source]
        if undeclared and call["stage"] != "placement":
            shown.append(sample)
        call["image_transfers"] = shown
    rename_replies(project_tmp, case.raw["placement_receipt"])
    if not undeclared:
        # The same record with SOURCE alone is accepted, so only the extra picture refuses.
        assert case.replay(case.raw).boxes == (X01_NEW_BOX,)
        return
    AuditExecutionReceiptV2.model_validate(case.raw["placement_receipt"])
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        case.replay(case.raw)
    assert refused.value.reason_code == ap.REASON_PROPOSAL_INVALID


@pytest.mark.parametrize("provider", ["local", *_providers()])
@pytest.mark.parametrize("change", ["dropped", "foreign"])
def test_replay_refuses_a_receipt_that_does_not_show_the_declared_user_reference(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, change: str
) -> None:
    case = _audited(provider, project_tmp, monkeypatch, samples=1, x01="none")
    calls = case.raw["placement_receipt"]["image_calls" if provider == "local" else "calls"]
    transfers = calls[0]["image_transfers"]
    assert len(transfers) == 2
    if change == "dropped":
        transfers.pop()
    else:
        transfers[1]["original_sha256"] = "0" * 64
    if provider in {"claude", "gemini"}:
        rename_replies(project_tmp, case.raw["placement_receipt"])
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        case.replay(case.raw)
    assert refused.value.reason_code == ap.REASON_PROPOSAL_INVALID


def _cat_audited(
    provider: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, *, samples: int
) -> SimpleNamespace:
    """An added cat whose placement names no anchor, so nothing is replayed but the pictures."""
    invoked = cloud.cat_invocation(project_tmp, placement.reviewed(max_extra_vlm_calls=1))
    if samples:
        invoked = _with_samples(project_tmp, invoked, samples)
    replies = [*cloud._scripted_cat_calls(), json.dumps(placement.cat_reply())]
    limits = replace(placement.LIMITS, automatic=True, planning_budget_seconds=120.0)
    if provider == "local":
        service = placement._service(project_tmp, ScriptedTransport(replies), limits)
    elif provider == "openai":
        service = openai_audit(
            project_tmp, replies, invoked, monkeypatch, max_images=3, placement=limits
        ).service
    else:
        service = cloud.build(provider, project_tmp, invoked, replies, placement=limits).service
    execution = service.audit(invoked)
    assert execution.placement_proposal is not None
    receipt = execution_audit_receipt(execution)
    assert receipt is not None and receipt.anchor_observation is None
    evidence = PendingPlacementEvidence.from_execution(execution.placement_proposal)
    assert evidence.anchor_observation_evidence is None
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None

    def replay(raw: dict[str, Any], request: Any) -> ap.VerifiedAnchorReplay | None:
        return ap.verify_placement_anchor_source(
            SimpleNamespace(),
            request,
            ledger,
            evidence,
            receipt.plan_sha256,
            json.dumps(raw).encode(),
        )

    return SimpleNamespace(
        raw={"status": "needs_review", "placement_receipt": receipt.model_dump(mode="json")},
        replay=replay,
        request=invoked.request,
        calls="image_calls" if provider == "local" else "calls",
    )


@pytest.mark.parametrize("samples", [0, 1])
@pytest.mark.parametrize("provider", ["local", *_providers()])
def test_a_placement_without_a_named_anchor_replays_with_its_own_pictures(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, samples: int
) -> None:
    case = _cat_audited(provider, project_tmp, monkeypatch, samples=samples)
    # No refusal, and no anchor reading to hand on.
    assert case.replay(case.raw, case.request) is None


@pytest.mark.parametrize(
    ("provider", "change"),
    [
        (provider, change)
        for provider in ("local", *_providers())
        for change in (
            "request_forgets",
            "dropped",
            "foreign",
            "reversed",
            "extra",
            "no_receipt",
            "other_plan",
        )
        # The test profile of Gemini sends two pictures at most, so one sample has no order.
        if (provider, change) != ("gemini", "reversed")
    ],
)
def test_a_placement_without_a_named_anchor_still_binds_its_reference_pictures(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, change: str
) -> None:
    samples = 1 if provider == "gemini" else 2
    case = _cat_audited(provider, project_tmp, monkeypatch, samples=samples)
    request = case.request
    transfers = case.raw["placement_receipt"][case.calls][0]["image_transfers"]
    assert len(transfers) == 1 + samples
    if change == "request_forgets":
        request = request.model_copy(update={"upstream_metadata": {}})
    elif change == "dropped":
        transfers.pop()
    elif change == "foreign":
        transfers[1]["original_sha256"] = "0" * 64
    elif change == "reversed":
        transfers[1:] = reversed(transfers[1:])
    elif change == "extra":
        transfers.append(transfers[1])
    elif change == "no_receipt":
        del case.raw["placement_receipt"]
    else:
        case.raw["placement_receipt"]["plan_sha256"] = "0" * 64
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        case.replay(case.raw, request)
    assert refused.value.reason_code == ap.REASON_PROPOSAL_INVALID


def test_cloud_v2_receipt_replays_anchor_observation(cloud_replay: CloudReplay) -> None:
    raw, replay, _, _ = cloud_replay
    assert replay(raw).boxes == (X01_BOX,)


@pytest.mark.parametrize(
    "change", ["missing_anchor", "foreign_job", "changed_reply", "doubled_call"]
)
def test_cloud_anchor_replay_refuses_invalid_provenance(
    cloud_replay: CloudReplay, project_tmp: Path, change: str
) -> None:
    raw, replay, _, _ = cloud_replay
    receipt = raw["placement_receipt"]
    anchor = receipt["anchor_observation"]
    if change == "missing_anchor":
        del receipt["anchor_observation"]
    elif change == "foreign_job":
        receipt["request_id"] = "other-job"
    elif change == "changed_reply":
        path = project_tmp / anchor["response_artifact_relative_path"]
        path.write_bytes(path.read_bytes() + b" ")
    else:
        calls = anchor["placement_calls"]
        calls.insert(0, dict(calls[0]))
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        replay(raw)
    assert refused.value.reason_code == "automatic_add_proposal_invalid"


def test_cloud_anchor_replay_refuses_coherently_rehashed_source(
    cloud_replay: CloudReplay, project_tmp: Path
) -> None:
    raw, replay, identity, output_dir = cloud_replay
    receipt = raw["placement_receipt"]
    anchor = receipt["anchor_observation"]
    relative = anchor["response_artifact_relative_path"]
    source_call = next(
        call for call in receipt["calls"] if call["response_artifact_relative_path"] == relative
    )
    path = project_tmp / relative
    payload = json.loads(path.read_bytes())
    row = next(item for item in payload.values() if "anchor_observation" in item)
    row["anchor_observation"]["box_xyxy_1000"][0] -= 1
    data = json.dumps(payload).encode()
    digest = hashlib.sha256(data).hexdigest()
    changed_relative = relative.replace(anchor["response_sha256"][:16], digest[:16])
    (project_tmp / changed_relative).write_bytes(data)
    for record in (anchor, source_call):
        record.update(response_sha256=digest, response_artifact_relative_path=changed_relative)
    rename_replies(project_tmp, receipt)

    # The rewritten reply and both receipt records agree. The stopped evidence still binds
    # the original reply, which must prevent the replacement from gaining authority.
    parsed = AuditExecutionReceiptV2.model_validate(receipt)
    verify_audit_receipt(ProjectPaths(project_tmp), parsed, output_dir, expected=identity)
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        replay(raw)
    assert refused.value.reason_code == "automatic_add_proposal_invalid"


@pytest.mark.parametrize("provider", ["local", *_providers()])
def test_auto_reference_stage_without_attachment_replays_original_vacancy(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    case = _audited(provider, project_tmp, monkeypatch, stage_case="no_attachment")
    assert case.outcome.auto_references is not None
    assert case.replay(case.raw).boxes == (X01_BOX,)


@pytest.mark.parametrize(
    "change",
    [
        "attachment",
        "changed_proposal",
        "removed_stage",
        "removed_binding",
        "tampered_stage",
        "foreign_binding",
        "new_placement_reply",
        "replan",
        "required_reference",
    ],
)
def test_stage_vacancy_requires_an_unchanged_source_only_placement_from_this_job(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    case = _audited(
        "claude",
        project_tmp,
        monkeypatch,
        stage_case=change if change in {"attachment", "changed_proposal"} else "no_attachment",
        samples=int(change == "required_reference"),
    )
    raw = case.raw
    binding = "unchanged_placement_reference_sha256"
    assert raw["auto_references"]["placement_response_sha256s"] == []
    if change in {"attachment", "changed_proposal"}:
        assert binding not in raw
    elif change == "removed_stage":
        raw.pop("auto_references")
        raw.pop(binding)
    elif change == "removed_binding":
        raw.pop(binding)
    elif change == "tampered_stage":
        raw["auto_references"]["trigger"] = "always"
    elif change == "foreign_binding":
        foreign = {**raw["placement_receipt"], "request_id": "other-job"}
        raw[binding] = canonical_sha256(
            (foreign, raw["placement_proposal"], raw["auto_references"])
        )
    elif change == "new_placement_reply":
        raw["auto_references"]["placement_response_sha256s"] = [raw[binding]]
        # A matching digest is insufficient when the stage issued a placement call.
        raw[binding] = canonical_sha256(
            (raw["placement_receipt"], raw["placement_proposal"], raw["auto_references"])
        )
    elif change == "replan":
        raw[ap.PLACEMENT_ROUTE_KEY] = {"index": 1}
    with pytest.raises(ap.AutomaticPlacementError) as refused:
        case.replay(raw)
    expected = (
        ap.REASON_PROPOSAL_INVALID
        if change == "changed_proposal"
        else "automatic_add_occlusion_exceeded"
    )
    assert refused.value.reason_code == expected


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("placement_physical", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("leaves_source_region", PlacementCode.RELATION_UNSATISFIED),
        ("source_occupied", PlacementCode.OCCLUSION_EXCEEDED),
    ],
)
def test_stage_cannot_override_a_dissent_spill_or_occupied_source(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str, code: PlacementCode
) -> None:
    case = _audited("local", project_tmp, monkeypatch, stage_case="no_attachment", x01=change)
    assert case.outcome.placement_proposal is None
    assert code.value in case.outcome.reason_codes


@given(field=st.sampled_from(("placement_response_sha256s", "plan_synthesis", "bundle_sha256")))
def test_canonical_stage_proof_cannot_use_defaulted_fields(field: str) -> None:
    ledger, _, _, _ = placement._vacant_region_case()
    stage = AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger="on_vlm_mismatch",
        ledger_sha256=ledger.sha256,
        destination="local",
        keywords=(),
        excluded=(),
        audit_calls=0,
        cap_reasons=(),
    ).model_dump(mode="json")
    assert ap._planning_auto_references(stage, ledger).ledger_sha256 == ledger.sha256
    stage.pop(field)
    with pytest.raises(ValueError, match="representation changed"):
        ap._planning_auto_references(stage, ledger)


@pytest.mark.parametrize(
    "change", ["second_keep", "duplicate_keep", "duplicate_witness", "foreign_ledger"]
)
def test_anchor_exemption_requires_one_keep_and_one_owned_witness(change: str) -> None:
    ledger, group, wire, witness = placement._vacant_region_case()
    witnesses = (witness,)
    if change == "second_keep":
        wire["keep"]["k0"]["boxes"].append([100, 100, 200, 300])
    elif change == "duplicate_keep":
        wire["keep"]["k0"]["boxes"].append(ANCHOR_BOX.copy())
    elif change == "duplicate_witness":
        witnesses = (witness, witness)
    else:
        other_ledger, _, _, _ = placement._vacant_region_case("physical")
        assert other_ledger.sha256 != ledger.sha256
        witnesses = (replace(witness, ledger_sha256=other_ledger.sha256),)
    result = validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, VOTE_LIMITS, wire),
        VOTE_LIMITS,
        original_prompt=ORIGINAL.raw_content,
        anchor_observations=witnesses,
        source_sha256=witness.source_sha256,
    )
    assert result.code is PlacementCode.OCCLUSION_EXCEEDED


TWO_ADD_PROMPT = prompt_envelope(
    "Add a bowl on the empty right area and a cup on the empty left area."
)
LEFT_BOX = (40, 450, 440, 900)
CUP_BOX = (80, 520, 380, 700)


def _two_add_ledger(left_role: str) -> RequirementLedger:
    raw = planner_payload()
    added, relation, anchor = planner_payload(role=left_role)["requirements"]
    added["excerpt"] = "cup"
    relation.update(excerpt="on the empty left area", depends_on=[3, 5], relation_anchor=5)
    anchor["excerpt"] = "empty left area"
    raw["requirements"].extend((added, relation, anchor))
    raw["non_visual"].append({"segment": 0, "excerpt": "and a"})
    payload = decode_planner_reply(raw, "v15", anchor_roles=True)
    analysis = analyse_planner_reply(TWO_ADD_PROMPT, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=TWO_ADD_PROMPT,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="offline-fixture",
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    return attach_language_record(
        ledger,
        payload,
        TWO_ADD_PROMPT,
        max_quote_characters=256,
        source_spans=analysis.source_spans,
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("bound", (None, None)),
        ("swapped", (PlacementCode.RELATION_UNSATISFIED, PlacementCode.RELATION_UNSATISFIED)),
        ("left_occupied", (None, PlacementCode.OCCLUSION_EXCEEDED)),
        ("left_physical", (None, PlacementCode.OCCLUSION_EXCEEDED)),
        ("borrowed_anchor", (PlacementCode.RELATION_UNSATISFIED, None)),
    ],
)
def test_two_added_objects_cannot_exchange_anchor_votes(
    case: str, expected: tuple[PlacementCode | None, PlacementCode | None]
) -> None:
    ledger = _two_add_ledger("physical" if case == "left_physical" else "free_region")
    rows = ledger.requirements
    indices = {item.text: index for index, item in enumerate(rows)}
    right = indices["empty right area"]
    left = indices["empty left area"]
    regions = {right: tuple(ANCHOR_BOX), left: LEFT_BOX}
    assert set(observation_anchor_ids(ledger)) == {rows[right].id, rows[left].id}
    right_box, left_box = (
        (LEFT_BOX, regions[right]) if case == "swapped" else (regions[right], LEFT_BOX)
    )
    witnesses = (
        AnchorObservation(rows[right].id, "vacant_region", right_box, SOURCE.sha256, ledger.sha256),
        AnchorObservation(
            rows[left].id,
            "occupied" if case == "left_occupied" else "vacant_region",
            None if case == "left_occupied" else left_box,
            SOURCE.sha256,
            ledger.sha256,
        ),
    )
    for slot, (noun, anchor, footprint, code) in enumerate(
        (("bowl", right, X01_BOX, expected[0]), ("cup", left, CUP_BOX, expected[1]))
    ):
        added = indices[noun]
        keeps = _placement_keep_indices(ledger, (added,))
        shown = dict(regions)
        if case == "borrowed_anchor" and anchor == right:
            # Keep the left region as a separate SOURCE witness, but propose its geometry
            # under the right anchor's ID. The geometry alone cannot lend the left vote.
            shown = {right: LEFT_BOX}
            footprint = CUP_BOX
        group = PlacementGroup(
            slot,
            noun,
            (added,),
            keeps,
            _placement_negative_indices(ledger),
            "on",
            rows[anchor].text,
            tuple(index for index in keeps if index in shown),
            rows[anchor].id,
        )
        _, _, wire, _ = placement._vacant_region_case()
        wire.update(
            object=noun,
            count_span=noun,
            new_boxes=[list(footprint)],
            keep={
                f"k{index}": {
                    "item": rows[keep].text,
                    "boxes": [list(shown[keep])] if keep in shown else [],
                }
                for index, keep in enumerate(keeps)
            },
        )
        wire["anchor"].update(
            name=rows[anchor].text,
            box=list(shown[anchor]),
            keep_item=f"k{keeps.index(anchor)}",
        )
        result = validate_placement(
            ledger,
            group,
            parse_placement_reply(ledger, group, VOTE_LIMITS, wire),
            VOTE_LIMITS,
            original_prompt=TWO_ADD_PROMPT.raw_content,
            anchor_observations=witnesses,
            source_sha256=SOURCE.sha256,
        )
        assert result.code is code


def _decide(
    ledger: RequirementLedger,
    group: PlacementGroup,
    wire: dict[str, Any],
    witnesses: tuple[AnchorObservation, ...],
    prompt: str = ORIGINAL.raw_content,
) -> PlacementDecision:
    return validate_placement(
        ledger,
        group,
        parse_placement_reply(ledger, group, VOTE_LIMITS, wire),
        VOTE_LIMITS,
        original_prompt=prompt,
        anchor_observations=witnesses,
        source_sha256=SOURCE.sha256,
    )


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("none", None),
        ("no_witness", PlacementCode.OCCLUSION_EXCEEDED),
        ("no_witness_small", None),
        ("planner_physical", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("reply_physical", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("reply_uncertain", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("keep_item_none", PlacementCode.KEEP_EVIDENCE_MISSING),
    ],
)
def test_an_unlisted_vacant_anchor_takes_its_box_from_the_anchor(
    change: str, expected: PlacementCode | None
) -> None:
    """The prompt asks for an empty list when a keep item is no visible object."""
    ledger, group, wire, witness = placement._vacant_region_case(
        "physical" if change == "planner_physical" else "free_region"
    )
    wire["keep"]["k0"]["boxes"] = []
    if change.startswith("reply_"):
        wire["anchor"]["role"] = change.removeprefix("reply_")
    if change == "keep_item_none":
        wire["anchor"]["keep_item"] = "none"
    if change == "no_witness_small":
        wire["new_boxes"] = [[650, 550, 800, 700]]
    witnesses = () if change.startswith("no_witness") else (witness,)
    assert _decide(ledger, group, wire, witnesses).code is expected


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("none", None),
        ("leaves_source_region", PlacementCode.RELATION_UNSATISFIED),
        ("leaves_anchor_region", PlacementCode.RELATION_UNSATISFIED),
        ("small_but_outside_source_region", PlacementCode.RELATION_UNSATISFIED),
        ("witness_missing", PlacementCode.OCCLUSION_EXCEEDED),
        ("witness_duplicate", PlacementCode.OCCLUSION_EXCEEDED),
        ("witness_physical", PlacementCode.OCCLUSION_EXCEEDED),
        ("placement_physical", PlacementCode.OCCLUSION_EXCEEDED),
        ("planner_physical", PlacementCode.OCCLUSION_EXCEEDED),
    ],
)
def test_live_x01_boxes_need_three_votes_and_a_box_inside_both_readings(
    change: str, expected: PlacementCode | None
) -> None:
    """Decision 1170: containment is the agreement, and it replaces no vote."""
    ledger, group, wire, witness = placement._vacant_region_case(
        "physical" if change == "planner_physical" else "free_region"
    )
    _x01_wire(wire, change)
    wire["keep"]["k0"]["boxes"] = [wire["anchor"]["box"]]
    witness = replace(witness, box=X01_SOURCE_REGION)
    if change == "leaves_source_region":
        witness = replace(witness, box=(*X01_SOURCE_REGION[:3], X01_NEW_BOX[3] - 1))
    elif change == "small_but_outside_source_region":
        wire["new_boxes"] = [[640, 790, 740, 860]]
    elif change == "witness_physical":
        witness = replace(witness, role="physical", box=None)
    witnesses = (witness,) * {"witness_missing": 0, "witness_duplicate": 2}.get(change, 1)
    assert _decide(ledger, group, wire, witnesses).code is expected


# A start and a length whose sum stays on the 0-1000 grid.
_EDGES = st.tuples(st.integers(0, 600), st.integers(1, 400))


@given(x=_EDGES, y=_EDGES, seen=st.booleans())
def test_property_an_unlisted_vacant_anchor_decides_like_a_listed_one(
    x: tuple[int, int], y: tuple[int, int], seen: bool
) -> None:
    ledger, group, wire, witness = placement._vacant_region_case()
    wire["new_boxes"] = [[x[0], y[0], x[0] + x[1], y[0] + y[1]]]
    witnesses = (witness,) if seen else ()
    listed = _decide(ledger, group, wire, witnesses)
    wire["keep"]["k0"]["boxes"] = []
    assert _decide(ledger, group, wire, witnesses) == listed


def _replayed_witnesses(
    ledger: RequirementLedger, payload: dict[str, Any], *, compared: bool
) -> tuple[tuple[AnchorObservation, ...], tuple[AnchorObservation, ...]]:
    """The witnesses the audit reads from one reply, and those its replay rebuilds from bytes."""
    data = json.dumps(payload).encode()
    digest = hashlib.sha256(data).hexdigest()
    verdicts = parse_observations(
        ledger,
        payload,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        reference_comparison=compared,
        anchor_source_sha256=SOURCE.sha256,
    )
    evidence = capture_anchor_observation_evidence(
        verdicts,
        source_sha256=SOURCE.sha256,
        ledger_sha256=ledger.sha256,
        observation_reply_sha256=digest,
    )
    assert evidence is not None
    path = "runs/anchor/vlm/reply.txt"
    receipt: Any = SimpleNamespace(
        source_sha256=SOURCE.sha256,
        original_prompt_sha256=ledger.original_prompt_sha256,
        artifacts=((path, digest),),
        anchor_observation=SimpleNamespace(
            prompt_revision=evidence.observation_prompt_revision,
            ledger_sha256=ledger.sha256,
            response_sha256=digest,
            response_artifact_relative_path=path,
        ),
    )
    rebuilt = verify_anchor_observation_evidence(
        evidence,
        ledger,
        receipt,
        data,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        reference_comparison=compared,
        max_response_bytes=len(data),
    )
    seen = tuple(row.anchor_observation for row in verdicts if row.anchor_observation is not None)
    return seen, rebuilt


# How far each edge of a region lies outside the new box; a negative margin cuts into the box.
_MARGINS = st.tuples(*(st.integers(-4, 150),) * 4)


def _around(box: tuple[int, int, int, int], margins: tuple[int, ...]) -> tuple[int, int, int, int]:
    left, top, right, bottom = margins
    return (box[0] - left, box[1] - top, box[2] + right, box[3] + bottom)


# Corner, size and margin ranges keep every region on the 0..1000 grid without clamping.
@given(
    corner=st.tuples(st.integers(150, 450), st.integers(150, 450)),
    size=st.tuples(st.integers(50, 400), st.integers(50, 400)),
    source_margins=_MARGINS,
    anchor_margins=_MARGINS,
    compared=st.booleans(),
)
def test_property_audit_and_replay_admit_exactly_a_box_inside_both_readings(
    corner: tuple[int, int],
    size: tuple[int, int],
    source_margins: tuple[int, ...],
    anchor_margins: tuple[int, ...],
    compared: bool,
) -> None:
    ledger, group, wire, _ = placement._vacant_region_case()
    new = (corner[0], corner[1], corner[0] + size[0], corner[1] + size[1])
    source_region, anchor_region = _around(new, source_margins), _around(new, anchor_margins)
    wire["scene_objects"] = []
    wire["anchor"]["box"] = list(anchor_region)
    wire["keep"]["k0"]["boxes"] = []
    wire["new_boxes"] = [list(new)]
    _, payload = observation_reply(ledger)
    row = next(item for item in payload.values() if "anchor_observation" in item)
    row["anchor_observation"]["box_xyxy_1000"] = list(source_region)
    seen, rebuilt = _replayed_witnesses(ledger, payload, compared=compared)
    audited = _decide(ledger, group, wire, seen)
    assert _decide(ledger, group, wire, rebuilt) == audited
    inside = all(
        region[0] <= new[0] and region[1] <= new[1] and new[2] <= region[2] and new[3] <= region[3]
        for region in (source_region, anchor_region)
    )
    assert audited.code is (None if inside else PlacementCode.RELATION_UNSATISFIED)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("vacant", None),
        ("reaches_the_new_box", PlacementCode.TOUCHES_PROTECTED),
        ("occupied", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("missing", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("duplicate", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("foreign_source", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("foreign_ledger", PlacementCode.KEEP_EVIDENCE_MISSING),
        ("planner_physical", PlacementCode.KEEP_EVIDENCE_MISSING),
    ],
)
def test_another_unlisted_vacant_region_stays_protected_by_its_source_witness(
    case: str, expected: PlacementCode | None
) -> None:
    ledger = _two_add_ledger("physical" if case == "planner_physical" else "free_region")
    rows = ledger.requirements
    indices = {item.text: index for index, item in enumerate(rows)}
    added, right, left = (indices[k] for k in ("bowl", "empty right area", "empty left area"))
    left_box = (40, 450, 700, 900) if case == "reaches_the_new_box" else LEFT_BOX
    left_witness = AnchorObservation(
        rows[left].id, "vacant_region", left_box, SOURCE.sha256, ledger.sha256
    )
    if case == "occupied":
        left_witness = replace(left_witness, role="occupied", box=None)
    elif case == "foreign_source":
        left_witness = replace(left_witness, source_sha256="a" * 64)
    elif case == "foreign_ledger":
        left_witness = replace(left_witness, ledger_sha256="a" * 64)
    right_box = (ANCHOR_BOX[0], ANCHOR_BOX[1], ANCHOR_BOX[2], ANCHOR_BOX[3])
    witnesses = (
        AnchorObservation(rows[right].id, "vacant_region", right_box, SOURCE.sha256, ledger.sha256),
        *(left_witness,) * {"missing": 0, "duplicate": 2}.get(case, 1),
    )
    keeps = _placement_keep_indices(ledger, (added,))
    group = PlacementGroup(
        0,
        "bowl",
        (added,),
        keeps,
        _placement_negative_indices(ledger),
        "on",
        rows[right].text,
        tuple(index for index in keeps if index in (right, left)),
        rows[right].id,
    )
    _, _, wire, _ = placement._vacant_region_case()
    wire["keep"] = {
        f"k{position}": {"item": rows[keep].text, "boxes": []}
        for position, keep in enumerate(keeps)
    }
    wire["anchor"].update(name=rows[right].text, keep_item=f"k{keeps.index(right)}")
    decision = _decide(ledger, group, wire, witnesses, TWO_ADD_PROMPT.raw_content)
    assert decision.code is expected
