"""Offline adapter and edit admission checks for the standalone v16 wire."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from google import genai
from google.genai import types

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import MaskTransport
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.gemini_flash_lite_planner import GeminiFlashLitePlannerProvider
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.planner_wire_schema import offered_change_kinds
from image_correction.qwen_client import OwnedRawResponse
from image_correction.requirement_ledger import CoverageVerdict, contextual_role_branches
from image_correction.requirement_planner import (
    PlannerProvider,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlanningResult,
)
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.config_factories import make_gemini_planner_settings, make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message
from tests.unit.test_gemini_flash_lite_planner import FakeSecretLoader
from tests.unit.test_gemini_flash_lite_planner import descriptor as gemini_descriptor
from tests.unit.test_planner_v16_binding import _on_wire, replay_cases, reply, row
from tests.unit.test_qwen_requirement_provider import _Client, _provider
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_support_assembly import SamExecutor, _approved, _capabilities, _mask, _request


def _transport_reply(unsafe: bool) -> str:
    if unsafe:
        return json.dumps(
            reply({"segment": 0, "excerpt": "red fox", "kind": "entity"}, contract_version="5")
        )
    return json.dumps(reply(row("red fox", "entity")))


async def _plan_with(provider: PlannerProvider, unsafe: bool) -> RequirementPlanningResult:
    service = make_requirement_planner_service(
        qwen=provider,
        include_source_image=False,
        wire_revision="v16",
        primary_repair_attempts=0,
        max_attempts=1,
    )
    result = await service.plan(invocation(raw="red fox", allow_cloud=True))
    if unsafe:
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
        assert not result.ledger.requirements
    else:
        assert result.decision is PlannerServiceDecision.COMPLETE
        (entity,) = result.ledger.requirements
        assert (entity.source.start, entity.source.end) == (0, 7)
        assert result.ledger.planner_payload_version == "6"
    return result


def _assert_v16_schema(schema: dict[str, Any], *, compact: bool = False) -> None:
    contract = schema["properties"]["contract_version"]
    row = schema["properties"]["requirements"]["items"]
    if compact:
        # Decision 873: Claude's grammar keeps scalar types. The local decoder binds v6.
        assert contract == {"type": "string"}
        assert "anyOf" not in row
        branches = [row]
    else:
        assert contract.get("const") == "6" or contract.get("enum") == ["6"]
        branches = row["anyOf"]
        # Wire v16.1: one branch per cell of the role rule (3 independent, 8 dependent). A
        # generation job (every call here) is offered no source-edit change kind (n7fix6), so a
        # cell that only an edit can fill (a counted removal, a swap) is not offered.
        offered = set(offered_change_kinds(edit_instruction=False))
        assert len(branches) == sum(
            1
            for dependent in (False, True)
            for cell in contextual_role_branches(dependent=dependent)
            if offered & set(cell.change_kinds)
        )
    assert all(branch["additionalProperties"] is False for branch in branches)
    assert all(
        {"role", "left_context", "right_context"} <= set(branch["required"]) for branch in branches
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("unsafe", [False, True], ids=["v6", "downgrade"])
async def test_claude_adapter_sends_v16_and_refuses_downgraded_reply(
    project_tmp: Path, unsafe: bool
) -> None:
    fake = FakeClient(message(_transport_reply(unsafe)))
    transport, _, _ = client(project_tmp, fake=fake)
    result = await _plan_with(ClaudeRequirementPlannerProvider(transport), unsafe)
    (sent,) = fake.calls
    prompt = json.loads(sent["messages"][0]["content"][-1]["text"])
    _assert_v16_schema(prompt["output_schema"])
    assert "Use contract_version 6." in sent["system"]
    # Claude's compact grammar leaves literal domains and branch checks to local validation.
    properties = sent["output_config"]["format"]["schema"]["properties"]
    # Edf1008: the one root literal the wire keeps is the pipeline-owned contract version.
    assert properties["contract_version"] == {"type": "string", "const": "6"}
    items = properties["requirements"]["items"]
    assert items["type"] == "object"
    assert items["additionalProperties"] is False
    assert {"role", "left_context", "right_context"} <= set(items["required"])
    assert fake.closed
    if unsafe:
        assert "binding_version" in result.ledger.planner_attempts[0].schema_error_codes


@pytest.mark.asyncio
@pytest.mark.parametrize("unsafe", [False, True], ids=["v6", "downgrade"])
async def test_gemini_sdk_sends_v16_and_refuses_downgraded_reply(unsafe: bool) -> None:
    requests: list[httpx.Request] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": _transport_reply(unsafe)}]},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    def factory(*, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        options = http_options.model_copy(
            update={"async_client_args": {"transport": httpx.MockTransport(respond)}}
        )
        return genai.Client(api_key=api_key, http_options=options)

    provider = GeminiFlashLitePlannerProvider(
        make_gemini_planner_settings(
            response_format_mode="provider_json_schema", max_output_tokens=8192
        ),
        FakeSecretLoader(),  # type: ignore[arg-type]
        gemini_descriptor(),
        client_factory=factory,  # type: ignore[arg-type]
        position="primary",
    )
    await _plan_with(provider, unsafe)
    (sent,) = requests
    schema = json.loads(sent.content)["generationConfig"]["responseJsonSchema"]
    _assert_v16_schema(schema)


@pytest.mark.asyncio
@pytest.mark.parametrize("unsafe", [False, True], ids=["v6", "downgrade"])
async def test_qwen_inline_sends_v16_and_refuses_downgraded_reply(unsafe: bool) -> None:
    raw = _transport_reply(unsafe)

    class InlineDouble(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            response = await super().request_inline_completion(**kwargs)
            encoded = raw.encode()
            return replace(
                response,
                content=raw,
                sha256=hashlib.sha256(encoded).hexdigest(),
                utf8_bytes=len(encoded),
            )

    fake = InlineDouble()
    result = await _plan_with(_provider(fake), unsafe)
    (sent,) = fake.calls
    _assert_v16_schema(sent["response_schema"])
    assert sent["stage"] == "requirement_normal"
    if unsafe:
        assert "binding_version" in result.ledger.planner_attempts[0].schema_error_codes


@pytest.mark.asyncio
async def test_qwen_v15_inline_request_preserves_the_v15_wire_bytes() -> None:
    raw = json.dumps(_on_wire(reply(row("red fox", "entity")), "v15"))

    class InlineDouble(_Client):
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            response = await super().request_inline_completion(**kwargs)
            return replace(
                response,
                content=raw,
                sha256=hashlib.sha256(raw.encode()).hexdigest(),
                utf8_bytes=len(raw.encode()),
            )

    fake = InlineDouble()
    result = await make_requirement_planner_service(
        qwen=_provider(fake),
        include_source_image=False,
        wire_revision="v15",
        primary_repair_attempts=0,
        max_attempts=1,
    ).plan(invocation(raw="red fox"))
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    (sent,) = fake.calls
    wire_bytes = json.dumps(
        sent["response_schema"],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    # n7fix6 moved these bytes on purpose: a generation job is no longer offered object_remove,
    # object_replace or a selector item. The v15 edit schema bytes are unchanged (see
    # ``test_n7fix6_planner_agreement``).
    assert hashlib.sha256(wire_bytes).hexdigest() == (
        "7b30f7c42e7e06e2f054471285f0e92bfe2191853c6567bb573e11c6b74c28a2"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("support", ["inside", "outside", "no-mask-route"])
async def test_v16_lowered_edit_keeps_selector_and_native_mask_admission(support: str) -> None:
    _, raw, _, body, _ = next(case for case in replay_cases() if case[0] == "obj-02-r3")
    transport = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    service = make_requirement_planner_service(
        qwen=transport,
        wire_revision="v16",
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=1,
    )
    result = await service.plan(invocation(raw=raw).model_copy(update={"edit_instruction": True}))
    ledger = result.ledger
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    (selector,) = ledger.source_selectors
    index = next(
        i for i, item in enumerate(ledger.requirements) if item.id == selector.edit_carrier
    )
    assert ledger.requirements[index].kind is RequirementKind.NEGATIVE
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i == index else RequirementStatus.SATISFIED,
            ObservationType.VISIBLE,
            "fixture",
        )
        for i in range(len(ledger.requirements))
    )
    bounds = (1, 1, 5, 6)
    roi = (0.125, 0.125, 0.625, 0.75)
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals={
            index: EditProposal(
                "existing_object",
                "bicycle",
                EditOperationKind.REMOVE,
                "Remove the bicycle.",
                source_selector_box=roi,
            )
        },
    )
    request = _request()
    assert request.evidence is not None
    plan = AuditPlan.validate_payload(
        payload, context=AuditPlanValidationContext(original_prompt=raw, policy=request.policy)
    )
    (region,) = plan.regions
    assert region.source_selector_box_xyxy_norm == roi
    digest = canonical_plan_sha256(plan)
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=request.reviewed_plan.provenance.model_copy(
            update={
                "plan_sha256": digest,
                "prompt_sha256": ledger.original_prompt_sha256,
            }
        ),
    )
    if support == "no-mask-route":
        request = replace(request, capabilities=_capabilities(MaskTransport.NONE))
    request = replace(
        request,
        reviewed_plan=replay,
        evidence=replace(request.evidence, plan_sha256=digest),
    )
    mask = _mask((0, 0, 8, 8) if support == "outside" else bounds)
    sam = SamExecutor((mask,))
    work = assemble_correction_pipeline_input(
        _approved(request, sam),
        sam_executor=sam,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    if support == "inside":
        assert sam.calls == 1
        assert work.support_status is SupportStatus.READY
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        assert work.edit_request.native_mask.image.data == mask
        assert work.edit_request.plan_sha256 == digest
    elif support == "outside":
        assert work.support_status is SupportStatus.NEEDS_REVIEW
        assert work.edit_request is None
        assert sam.calls == 1
        assert work.support_reason_code == "source_selector_mask_scope"
    else:
        assert work.support_status is SupportStatus.UNSUPPORTED
        assert work.edit_request is None
        assert sam.calls == 0
        assert work.support_reason_code == "source_selector_mask_transform"


@pytest.mark.parametrize(
    ("scope", "support", "expected_status", "expected_reason", "expected_sam_calls"),
    [
        ("all", "inside", SupportStatus.UNSUPPORTED, "source_selector_mask_transform", 0),
        ("remove_only", "inside", SupportStatus.READY, None, 1),
        ("remove_only", "outside", SupportStatus.NEEDS_REVIEW, "source_selector_mask_scope", 1),
        (
            "remove_only",
            "no-mask-route",
            SupportStatus.UNSUPPORTED,
            "source_selector_mask_transform",
            0,
        ),
    ],
)
def test_v16_source_selector_remove_mask_dilation_scope(
    scope: str,
    support: str,
    expected_status: SupportStatus,
    expected_reason: str | None,
    expected_sam_calls: int,
) -> None:
    import hashlib

    from image_correction.audit_plan import (
        AuditPlan,
        AuditPlanValidationContext,
    )
    from image_correction.deterministic_composite import (
        CandidateColorMetadata,
        PreservationStrategy,
        PreservationStrategyName,
    )
    from image_correction.evaluation_replay import (
        PlannerEvidenceSource,
        ReviewedPlanProvenance,
        ReviewedPlanReplay,
        canonical_plan_sha256,
    )
    from image_correction.resources import configured_tf32
    from image_correction.sam3_contracts import SamProvenance
    from image_correction.support_assembly import (
        CorrectionPolicy,
        SupportAssemblyEvidence,
        SupportAssemblyRequest,
        policy_sha256,
    )

    plan_payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "Remove the sticker from the bottle.",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "no sticker",
                },
                "depends_on": [],
                "status": "violated",
                "evidence": "A sticker appears on the bottle.",
                "observation_type": "visible",
            }
        ],
        "entities": [
            {
                "id": "e1",
                "description": "The visible sticker.",
                "visibility": "visible",
                "box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "sam_text": "sticker",
                "selection": "roi",
                "selector_box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
                "source_selector_box_xyxy_norm": [0.25, 0.25, 0.75, 0.75],
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Select the sticker inside its grounded selector box.",
            }
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": "remove",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "reference_ids": [],
                "change_instruction": "Remove the visible sticker cleanly.",
                "preserve_content": ["The bottle."],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Pure remove with grounded source selector box.",
    }
    policy = CorrectionPolicy(
        allow_layout_change=False,
        allow_pose_change=False,
        allow_global_edit=False,
        preservation_mode="semantic",
        max_extra_vlm_calls=1,
    )
    validated = AuditPlan.validate_payload(
        plan_payload,
        context=AuditPlanValidationContext(
            original_prompt="a clean bottle with no sticker",
            policy=policy,
        ),
    )
    digest = canonical_plan_sha256(validated)
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (20, 30, 40)).save(buf, format="PNG")
    source = buf.getvalue()
    source_sha = hashlib.sha256(source).hexdigest()
    replay = ReviewedPlanReplay(
        plan=validated,
        provenance=ReviewedPlanProvenance(
            replay_id="replay-1",
            plan_id="plan-1",
            evidence_source=PlannerEvidenceSource.QWEN_LIVE,
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            prompt_revision="V06",
            prompt_sha256="a" * 64,
            source_sha256=source_sha,
            config_sha256="c" * 64,
            plan_sha256=digest,
            reviewed=True,
            frozen=True,
            reviewed_by="reviewer-1",
        ),
    )
    strategy = PreservationStrategy(
        name=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        inner_feather_px=0,
        png_compress_level=6,
        max_final_bytes=1 << 20,
        max_image_pixels=1 << 20,
        max_feather_pixel_passes=1 << 30,
        candidate_color_metadata=CandidateColorMetadata.UNDECLARED,
        restore_resample="bicubic",
        source_resample="bicubic",
        mask_dilation_px=16,
        max_resolution=None,
        mask_dilation_scope=scope,  # type: ignore[arg-type]
    )
    transport = MaskTransport.NONE if support == "no-mask-route" else MaskTransport.NATIVE_MASK
    caps = _capabilities(transport)
    mask = _mask((0, 0, 8, 8) if support == "outside" else (2, 2, 6, 6))
    sam = SamExecutor((mask,))
    sam_prov = SamProvenance(
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
        tf32=configured_tf32(False),
    )
    request = SupportAssemblyRequest(
        job_id="job-1",
        source_image_id="source-1",
        source_bytes=source,
        reviewed_plan=replay,
        capabilities=caps,
        policy=policy,
        expected_sam_provenance=sam_prov,
        max_image_pixels=64,
        sam_timeout_seconds=120.0,
        sam_max_candidates=32,
        evidence=SupportAssemblyEvidence(
            evidence_id="support-evidence-1",
            source_image_id="source-1",
            source_sha256=source_sha,
            plan_sha256=digest,
            policy_sha256=policy_sha256(policy),
            config_sha256="c" * 64,
            reviewed_by="reviewer-1",
            reviewed=True,
            frozen=True,
            protected_evidence_complete=True,
        ),
    )
    work = assemble_correction_pipeline_input(
        _approved(request, sam),
        sam_executor=sam,
        preservation_strategy=strategy,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status is expected_status
    assert work.support_reason_code == expected_reason
    assert sam.calls == expected_sam_calls
    if expected_status is SupportStatus.READY:
        assert work.edit_request is not None and work.edit_request.native_mask is not None
        assert work.edit_request.native_mask.image.data == mask
