"""R3-MINT-HARNESS: two routes and two counted removals through the real automatic mint.

Requirements: R-252, R-050 (decisions 303b, 306, 307). The planning side is native: labelled
planner and auditor doubles produce the counted-removal plan for the job's own prompt, so the
stored review bundle, the review authority and the plan registered by
``register_automatic_plan`` agree and the mint runs end to end over a two-route chain.
Labelled doubles: the planner and auditor replies, SAM (``UniqueSam``), the count selector (the
VLM reply) and the route interruption; no editor, model or provider runs.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import test_correction_runtime as runtime_tests
from test_correction_gate import UnusedQwenProvider

import image_correction.correction_review_operator as operator_module
from image_correction.audit_service import QwenAuditService
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_gate import CorrectionGateInvocation
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.count_removal import CountSelectionOutcome
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.language_fields import attach_language_record, ledger_count_readings
from image_correction.masking import combine_masks
from image_correction.observation_audit import _requirement_label
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClient, qwen_client_config_from_settings
from image_correction.requirement_ledger import (
    ExtractionMethod,
    ledger_from_planner_payload,
    planner_segments,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    RequirementPlannerPayload,
)
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.support_assembly import (
    SupportStatus,
    assemble_correction_pipeline_input,
)
from image_correction.support_preview import FrozenSupportPreview
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.count_model_context import (  # noqa: F401
    explicit_count_models,
    remember_model_ledger,
)
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_automatic_mint import automatic_fixture, routes_of
from tests.unit.test_count_removal import COUNTED, LIMITS, PLATES, SIDE
from tests.unit.test_count_removal_pairs import COUNT_REGION, PLATES_REGION, UniqueSam
from tests.unit.test_count_removal_support import EVIDENCE, ON
from tests.unit.test_observation_audit import ScriptedTransport
from tests.unit.test_reviewed_fork import QWEN_ALIAS, ROUTE

FLUX = "flux2-klein-images-edit"
PAIR_PROMPT = "two cups, 2 plates, cup on table"
PAIR_ITEMS = (
    ("count", "two cups"),
    ("entity", "cups"),
    ("count", "2 plates"),
    ("entity", "plates"),
    ("relation", "cup on table"),
)
SINGLE_PROMPT = "two cups, cup on table"
SINGLE_ITEMS = (("count", "two cups"), ("entity", "cups"), ("relation", "cup on table"))
pytestmark = pytest.mark.usefixtures("explicit_count_models")
# UniqueSam reports three one-pixel instances per query; each removal keeps a different one.
PICKS = {COUNT_REGION: "c0-0", PLATES_REGION: "c1-1"}


def planner_reply(
    envelope: Any, items: tuple[tuple[str, str], ...], declarations: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    segments = planner_segments(envelope)
    body = {
        "coverage_complete": True,
        "language": ["en"],
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": next(item.index for item in segments if excerpt in item.text),
                "kind": kind,
                "excerpt": excerpt,
                "atomic": True,
                "polarity": "affirmative",
                **declarations[index],
            }
            for index, (kind, excerpt) in enumerate(items)
        ],
    }
    return current_planner_reply(body)


def scripted_planner(
    items: tuple[tuple[str, str], ...], declarations: dict[int, dict[str, Any]]
) -> type:
    """A labelled Qwen planner double: the typed requirements the fixture prompt reads as."""

    class ScriptedQwenPlanner(UnusedQwenProvider):
        async def complete(self, *, invocation: Any, **_kwargs: Any) -> PlannerProviderCompletion:
            content = json.dumps(planner_reply(invocation.original_prompt, items, declarations))
            return PlannerProviderCompletion(
                provider_id=self.descriptor.provider_id,
                model_id=self.descriptor.model_id,
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
            )

    return ScriptedQwenPlanner


async def counted_harness(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    pair: bool,
) -> Any:
    """A planned automatic parent over the two-route chain whose own plan has counted removals.

    The plan comes from the planning step for the job's own prompt, so the stored bundle, the
    review authority and the registered plan agree (no bundle swap). The F2 count switch is
    set in the validated profile, so the config hash the grants bind covers it.
    """

    from tests.unit import test_reviewed_fork as fork_module

    original_request = fork_module.request
    prompt = PAIR_PROMPT if pair else SINGLE_PROMPT
    items = PAIR_ITEMS if pair else SINGLE_ITEMS
    declarations = {
        0: {
            "change_kind": "object_remove",
            "depends_on": [1],
            "count_basis": "total",
            "count_value": 2,
            "count_unit": "single",
            "count_quote": "two",
            "count_noun_quote": "cups",
        },
        1: {"change_kind": "attribute", "plain_noun_phrase": True},
    }
    if pair:
        declarations |= {
            2: {
                "change_kind": "object_remove",
                "depends_on": [3],
                "count_basis": "total",
                "count_value": 2,
                "count_unit": "single",
                "count_quote": "2",
                "count_noun_quote": "plates",
            },
            3: {"change_kind": "attribute", "plain_noun_phrase": True},
            4: {"change_kind": "layout", "depends_on": [1]},
        }
    else:
        declarations[2] = {"change_kind": "layout", "depends_on": [1]}

    def prompted(source: bytes) -> Any:
        return original_request(source).model_copy(update={"original_prompt": prompt})

    proposals = {0: COUNTED, 2: PLATES} if pair else {0: COUNTED}

    def observation_auditor(
        root: Path, _invocation: CorrectionGateInvocation, calls: list[str]
    ) -> QwenAuditService:
        # The model double supplies observations and proposals. The real audit service
        # attaches preservation provenance after validation and records the audit receipt.
        ledger = planner_ledger(_invocation.planning.original_prompt)
        observed = {
            f"r{index}": {
                "requirement": _requirement_label(ledger, ledger.requirements[index]),
                "evidence": "Visible in the source.",
                "answer": "no - shown but different"
                if index in proposals
                else "yes - clearly shown",
            }
            for index in range(len(items))
        }
        proposed = {
            f"r{index}": {
                "requirement": _requirement_label(ledger, ledger.requirements[index]),
                "instruction": proposal.instruction,
                "action": "existing_object:remove",
                "target": proposal.target,
                "target_requirement_id": ledger.requirements[index + 1].id,
                "selection": "all",
                "remove_count": proposal.remove_count,
                "target_quote": proposal.target_quote,
            }
            for index, proposal in proposals.items()
        }

        class CountAuditTransport(ScriptedTransport):
            def create_completion(self, **kwargs: Any) -> dict[str, Any]:
                calls.append("audit")
                return {**super().create_completion(**kwargs), "model": QWEN_ALIAS}

        transport = CountAuditTransport([json.dumps(observed), json.dumps(proposed)])
        config = qwen_client_config_from_settings(counted_resolved(root), stage="audit")
        return QwenAuditService(
            paths=ProjectPaths(root),
            renderer=VlmPromptRenderer(root),
            client_context=lambda: QwenClient(
                project_root=root, config=config, transport=transport
            ),
            protocol="observation_first_v1",
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
            count_removal=LIMITS,
        )

    def planner_ledger(envelope: Any, enhanced: Any = None) -> Any:
        payload = RequirementPlannerPayload.model_validate(
            planner_reply(envelope, items, declarations)
        )
        ledger = ledger_from_planner_payload(
            original=envelope,
            enhanced=enhanced,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="qwen-requirement-planner",
            attempts=(),
            edit_instruction=False,
            order_verdicts=None,
        )
        ledger = attach_language_record(ledger, payload, envelope, max_quote_characters=64)
        remember_model_ledger(ledger)
        return ledger

    monkeypatch.setattr(fork_module, "request", prompted)
    monkeypatch.setattr(runtime_tests, "UnusedQwenProvider", scripted_planner(items, declarations))
    monkeypatch.setattr(fork_module, "annotated_model_ledger", planner_ledger)
    monkeypatch.setattr(fork_module, "_qwen_auditor", observation_auditor)
    original_planner_factory = runtime_tests.make_requirement_planner_service

    def configured_planner(**kwargs: Any) -> Any:
        return original_planner_factory(
            language_fields_mode="required", language_fields_max_quote_characters=64, **kwargs
        )

    monkeypatch.setattr(runtime_tests, "make_requirement_planner_service", configured_planner)
    chain = (FLUX, ROUTE)
    automatic_fixture(monkeypatch, chain=chain)
    automatic_resolved = fork_module._planned_parent.__globals__["_resolved"]

    def counted_resolved(root: Path, language_fields: dict[str, Any] | None = None) -> Any:
        payload = automatic_resolved(root, language_fields=language_fields).settings.model_dump(
            mode="python"
        )
        payload["correction"]["review"]["automatic_count_removal"] = ON.model_dump()
        fields = payload["requirement_planner"]["language_fields"]
        fields["mode"] = "required"
        # C11 e3 (63789d52): both repair keys are required under ``required``; no split call, the
        # same test-only values as ``with_test_authority``.
        # Assigned, not ``setdefault``: an explicit ``None`` left by the base dump must not survive.
        fields["mixed_span_repair_max_calls"] = 0
        fields["mixed_span_repair_timeout_seconds"] = 30.0
        fields["mixed_span_repair_max_split_items"] = 64
        return resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_resolved", counted_resolved)
    h = await fork_module._planned_parent(project_tmp, project_root, monkeypatch)
    carried = ledger_count_readings(h.ledger)
    assert [(reading.value, reading.noun) for reading in carried.values()] == (
        [(2, "cups"), (2, "plates")] if pair else [(2, "cups")]
    )
    assert [
        region.get("target_quotes")
        for region in h.plan_payload["regions"]
        if region.get("selection") == "count"
    ] == ([["cups"], ["plates"]] if pair else [["cups"]])
    capability_id = h.composition.route_capability_ids[ROUTE]
    h.composition = replace(
        h.composition,
        route_capability_ids=dict.fromkeys(chain, capability_id),
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    job = h.runtime.store.get_job(h.parent_id)
    assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    return h


class Selector:
    """Labelled VLM double: picks the scripted instance of every counted region it is asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, task: Any, _ledger: Any, _deadline: float) -> Any:
        self.asked.append(task.region_id)
        return CountSelectionOutcome((PICKS[task.region_id],), None), EVIDENCE


class InterruptedRoute:
    """Labelled interruption: registration of one route index fails, as a crash mid-mint would."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, index: int) -> None:
        self.index = index
        self.armed = True
        self._real = operator_module.register_human_reviewed_plan
        monkeypatch.setattr(operator_module, "register_human_reviewed_plan", self)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if self.armed and kwargs.get("_route_index") == self.index:
            raise OperatorReviewError("labelled interruption before this route was registered")
        return self._real(*args, **kwargs)


def counted_mint(h: Any, sam: Any, selector: Selector) -> Any:
    return operator_module.register_automatic_plan(
        h.composition,
        h.parent_id,
        evaluated_at=datetime.now(UTC),
        sam_executor=sam,
        count_selector=selector,
    )


def stored_grants(h: Any, result: Any) -> list[Any]:
    return [
        h.composition.registry.resolve(authorization_id, actor_id="actor-1")
        for authorization_id in result.authorization_ids
    ]


def count_bindings(stored: Any) -> dict[str, dict[str, Any]]:
    evidence = stored.support_request.evidence
    return {
        region_id: approval.count_selection.model_dump(mode="json")
        for region_id, approval in sorted(evidence.plural_candidates.items())
    }


async def test_two_removals_mint_end_to_end_to_the_editor_request(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EDIT-BATCHING N2: the real mint binds both k-selections and assembly edits both unions."""

    h = await counted_harness(project_tmp, project_root, monkeypatch, pair=True)
    sam, selector = UniqueSam(count=3), Selector()
    try:
        result = counted_mint(h, sam, selector)
        # One SAM preview and one VLM selection per counted region, in plan order.
        assert (sam.calls, selector.asked) == (1, [COUNT_REGION, PLATES_REGION])
        assert result.service_ids == (FLUX, ROUTE)
        grants = stored_grants(h, result)
        bound = count_bindings(grants[0])
        assert {region: item["selected_candidate_ids"] for region, item in bound.items()} == {
            region: [pick] for region, pick in PICKS.items()
        }
        plan = grants[0].support_request.reviewed_plan.plan
        requirement_of = {item.id: item.requirement_ids[0] for item in plan.edits}
        assert {region: item["requirement_id"] for region, item in bound.items()} == {
            COUNT_REGION: requirement_of["edit_requirement_0"],
            PLATES_REGION: requirement_of["edit_requirement_2"],
        }
        assert len({item["union_mask_sha256"] for item in bound.values()}) == 2
        assert count_bindings(grants[1]) == bound, "both routes carry the same bound selections"
        evidence = grants[0].support_request.evidence
        assert evidence.preview_artifact_id is not None
        preview = FrozenSupportPreview.model_validate_json(
            h.runtime.store.read_artifact(evidence.preview_artifact_id), strict=True
        )
        assert preview.response is not None
        masks = {
            item.candidate_id: base64.b64decode(item.mask_png_base64)
            for query in preview.response.results
            for item in query.candidates
        }
        for region, item in bound.items():
            assert (
                item["union_mask_sha256"]
                == combine_masks((masks[PICKS[region]],), width=SIDE, height=SIDE).sha256
            )
        expected = combine_masks(
            tuple(masks[pick] for pick in PICKS.values()), width=SIDE, height=SIDE
        )
        for stored in grants:
            work = assemble_correction_pipeline_input(
                stored.support_request,
                preservation_strategy=NATIVE_ONLY_PRESERVATION,
                host_contact_base_fraction=1.0,
            )
            assert work.support_status is SupportStatus.READY, work.support_reason_code
            assert work.edit_request.native_mask.image.descriptor.sha256 == expected.sha256
            assert [item.edit_id for item in work.edit_request.edits] == [
                "edit_requirement_0",
                "edit_requirement_2",
            ]
    finally:
        await h.runtime.close()


async def test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """COUNT-REMOVE N1: only route 0 holds its grant, so the resume derives its evidence again.

    A resume that took the stored-grant shortcut for a partial set (the ``all`` -> ``any``
    mutant) would mint route 1 without a count selection and stop at registration.
    """

    h = await counted_harness(project_tmp, project_root, monkeypatch, pair=False)
    sam, selector = UniqueSam(count=3), Selector()
    interruption = InterruptedRoute(monkeypatch, 1)
    try:
        first = counted_mint(h, sam, selector)
        assert first.service_ids == (FLUX,) and len(routes_of(h)) == 1
        assert (sam.calls, selector.asked) == (1, [COUNT_REGION])
        interruption.armed = False
        second = counted_mint(h, sam, selector)
        assert second.service_ids == (FLUX, ROUTE) and len(routes_of(h)) == 2
        assert second.authorization_ids[0] == first.authorization_ids[0]
        # The frozen preview is reused (one SAM call in all); the selection is derived again.
        assert (sam.calls, selector.asked) == (1, [COUNT_REGION, COUNT_REGION])
        early, late = stored_grants(h, second)
        bound = count_bindings(late)
        assert {region: item["selected_candidate_ids"] for region, item in bound.items()} == {
            COUNT_REGION: [PICKS[COUNT_REGION]]
        }
        assert count_bindings(early) == bound
    finally:
        await h.runtime.close()


async def test_a_complete_grant_set_resumes_without_a_new_preview_or_selection(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The complete set is reused as stored: no SAM preview, no VLM selection, same grants."""

    h = await counted_harness(project_tmp, project_root, monkeypatch, pair=False)
    sam, selector = UniqueSam(count=3), Selector()
    try:
        first = counted_mint(h, sam, selector)
        assert first.service_ids == (FLUX, ROUTE)
        again = counted_mint(h, sam, selector)
        assert again.authorization_ids == first.authorization_ids
        assert (sam.calls, selector.asked, len(routes_of(h))) == (1, [COUNT_REGION], 2)
    finally:
        await h.runtime.close()
