"""Semantic-default authorization and diagnostic CPU contracts; judges are doubles."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_observation_audit import ledger, policy
from test_reviewed_authorizations import _stored_review_probe
from test_support_assembly import _request
from test_technical_verifier import mask, request

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, RequirementKind
from image_correction.config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.global_edits import global_requirement_allowed
from image_correction.observation_audit import edit_schema, parse_edit_proposals
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    runtime_config_sha256,
)
from image_correction.support_assembly import assemble_correction_pipeline_input, policy_sha256
from image_correction.technical_verifier import TechnicalOutcome, verify_raw_candidate
from tests.config_factories import with_policy_flags

ROOT = Path(__file__).resolve().parents[2]


@given(
    kind=st.sampled_from(
        [item.value for item in RequirementKind] + ["GLOBAL", "GL", "global ", "g\u043blobal"]
    ),
    targets=st.lists(st.text(min_size=1, max_size=10), max_size=3).map(tuple),
    operation=st.sampled_from(
        [
            "global",
            "attribute",
            "add",
            "remove",
            "replace",
            "relation",
            "interaction",
            "reshape_pose",
            "GLOBAL",
        ]
    ),
    requested=st.booleans(),
    deployed=st.booleans(),
)
def test_global_allowlist_property(
    kind: str, targets: tuple[str, ...], operation: str, requested: bool, deployed: bool
) -> None:
    allowed = global_requirement_allowed(
        kind, targets, operation, request_permission=requested, deployment_permission=deployed
    )
    assert allowed == (
        kind == "global" and not targets and operation == "global" and requested and deployed
    )
    # Vary each conjunct with the other gates satisfied: sparse conjunctions must
    # not let randomized coverage miss unauthorized counterexamples.
    assert global_requirement_allowed(
        kind, (), "global", request_permission=True, deployment_permission=True
    ) is (kind == "global")
    assert global_requirement_allowed(
        "global", targets, "global", request_permission=True, deployment_permission=True
    ) is (not targets)
    assert global_requirement_allowed(
        "global", (), operation, request_permission=True, deployment_permission=True
    ) is (operation == "global")
    assert (
        global_requirement_allowed(
            "global", (), "global", request_permission=requested, deployment_permission=True
        )
        is requested
    )
    assert (
        global_requirement_allowed(
            "global", (), "global", request_permission=True, deployment_permission=deployed
        )
        is deployed
    )


@pytest.mark.parametrize("kind", list(RequirementKind))
@pytest.mark.parametrize("targeted", [False, True])
def test_planner_whole_image_offered_only_for_untargeted_gl(
    kind: RequirementKind, targeted: bool
) -> None:
    trusted = ledger(tagged=True)
    changed = trusted.requirements[3].model_copy(
        update={"kind": kind, "depends_on": ("q1",) if targeted else ()}
    )
    trusted = trusted.model_copy(update={"requirements": (*trusted.requirements[:3], changed)})
    schema = edit_schema(trusted, (3,), policy())
    allowed = kind is RequirementKind.GLOBAL and not targeted
    assert ("whole_image" in schema["properties"]["r3"]["properties"]["action"]["enum"]) == allowed
    reply = {
        "r3": {
            "requirement": changed.text,
            "instruction": "Transform the scene.",
            "action": "whole_image",
            "target": "scene",
        }
    }
    if "selection" in schema["properties"]["r3"]["properties"]:
        reply["r3"]["selection"] = "one"
    if allowed:
        operation = parse_edit_proposals(trusted, reply, (3,), policy())[3].operation
        assert operation is not None and operation.value == "global"
    else:
        with pytest.raises(ValueError):
            parse_edit_proposals(trusted, reply, (3,), policy())


def _profile(tmp_path: Path, data: dict[str, Any]) -> ResolvedRuntimeSettings:
    directory = tmp_path / "configs"
    directory.mkdir(exist_ok=True)
    (directory / "test.yaml").write_text(yaml.safe_dump(data), encoding="utf-8", newline="\n")
    return load_runtime_settings("configs/test.yaml", tmp_path)


@pytest.mark.parametrize("key", ["preservation_mode", "allow_global_edit", "allow_partial_result"])
def test_missing_policy_key_is_refused(tmp_path: Path, key: str) -> None:
    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del data["policy"][key]
    with pytest.raises(ConfigurationError, match=f"policy.{key}"):
        _profile(tmp_path, data)


@pytest.mark.parametrize("key", ["outside_support_mode", "max_outside_support_change_ratio"])
def test_missing_route_key_is_refused(tmp_path: Path, key: str) -> None:
    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = next(iter(data["correction"]["technical_verification"]))
    del data["correction"]["technical_verification"][route][key]
    with pytest.raises(ConfigurationError, match=key):
        _profile(tmp_path, data)


def test_uncalibrated_gate_is_refused_precisely(tmp_path: Path) -> None:
    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = next(iter(data["correction"]["technical_verification"]))
    data["correction"]["technical_verification"][route]["outside_support_mode"] = "gate"
    with pytest.raises(ConfigurationError, match="gate requires calibration"):
        _profile(tmp_path, data)


def test_profile_overrides_propagate_to_selected_route(tmp_path: Path) -> None:
    from image_correction.candidate_coordinator import candidate_settings_from_runtime
    from image_correction.correction_composition import technical_profiles_from_runtime

    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    data["policy"].update(preservation_mode="pixel_exact")
    with_policy_flags(data["policy"], allow_global_edit=False)
    routes = data["correction"]["technical_verification"]
    for value in routes.values():
        value.update(outside_support_mode="report", max_outside_support_change_ratio=0.73)
    resolved = _profile(tmp_path, data)
    assert resolved.settings.policy.preservation_mode == "pixel_exact"
    from image_correction.correction_runtime import correction_settings_from_runtime

    assert correction_settings_from_runtime(resolved).preservation_mode == "pixel_exact"
    assert candidate_settings_from_runtime(resolved).allow_global_edit is False
    for value in technical_profiles_from_runtime(resolved).values():
        assert value.outside_support_mode == "report"
        assert value.max_outside_support_change_ratio == 0.73


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("off", TechnicalOutcome.PASSED),
        ("report", TechnicalOutcome.PASSED),
        ("gate", TechnicalOutcome.NOT_COMPLETED),
    ],
)
def test_outside_support_mode_controls_only_leakage(mode: str, expected: TechnicalOutcome) -> None:
    value = request(support=mask((0, 0, 1, 1)))
    value = value.model_copy(update={"outside_support_mode": mode})
    report = verify_raw_candidate(value)
    assert report.outcome is expected
    if mode == "report":
        assert report.pixel_metrics is not None
        assert report.pixel_metrics.outside_support_change_ratio is not None
        assert report.pixel_metrics.outside_support_changed_pixels == 1
        assert report.pixel_metrics.outside_support_change_ratio > 0.0


def test_global_permission_false_returns_precise_refusal() -> None:
    support = _request("global")
    denied = support.policy.model_copy(update={"allow_global_edit": False})
    support = replace(
        support,
        policy=denied,
        evidence=replace(support.evidence, policy_sha256=policy_sha256(denied)),
    )
    result = assemble_correction_pipeline_input(
        support, preservation_strategy=NATIVE_ONLY_PRESERVATION, host_contact_base_fraction=1.0
    )
    assert result.support_reason_code == "global_edit_not_permitted"


@pytest.mark.parametrize(
    "kind", ["attribute", "negative", "count", "entity", "identity", "event", "relation"]
)
def test_global_plan_laundering_is_refused(kind: str) -> None:
    support = _request("global")
    payload = deepcopy(support.reviewed_plan.plan.model_dump(mode="json"))
    payload["requirements"][0]["kind"] = kind
    with pytest.raises(ValidationError):
        AuditPlan.validate_payload(
            payload,
            context=AuditPlanValidationContext(original_prompt="Fix item", policy=support.policy),
        )


def test_m6_approval_binds_stored_plan_and_both_permissions() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    support = _request("global")
    digest = runtime_config_sha256(resolved)
    replay = support.reviewed_plan.model_copy(
        update={
            "provenance": support.reviewed_plan.provenance.model_copy(
                update={"config_sha256": digest}
            )
        }
    )
    support = replace(
        support, reviewed_plan=replay, evidence=replace(support.evidence, config_sha256=digest)
    )
    store, registry, authorization, _raw = _stored_review_probe(support)
    registry._resolved = resolved
    context = authorization.audit_context
    approval = registry.automatic_global_region_approval(
        "job-1",
        actor_id="actor-1",
        expected_bundle_sha256=store.records["review"].sha256,
        audit_context=context,
    )
    assert approval.approval_source == "automatic"
    assert approval.plan_sha256 == support.reviewed_plan.provenance.plan_sha256
    assert approval.approved_global_region_ids == frozenset({"r-global"})
    assert approval.policy_sha256 == policy_sha256(support.policy)
    with pytest.raises((ValueError, ReviewedAuthorizationError)):
        registry.automatic_global_region_approval(
            "job-1",
            actor_id="other",
            expected_bundle_sha256=store.records["review"].sha256,
            audit_context=context,
        )
    with pytest.raises((ValueError, ReviewedAuthorizationError)):
        registry.automatic_global_region_approval(
            "job-1", actor_id="actor-1", expected_bundle_sha256="0" * 64, audit_context=context
        )
    # A changed deployment or request cannot reuse a recipe.
    registry._resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "policy": resolved.settings.policy.model_copy(update={"allow_global_edit": False})
            }
        ),
    )
    with pytest.raises((ValueError, ReviewedAuthorizationError)):
        registry.automatic_global_region_approval(
            "job-1",
            actor_id="actor-1",
            expected_bundle_sha256=store.records["review"].sha256,
            audit_context=context,
        )


@pytest.mark.parametrize(
    "attack",
    [
        "none",
        "deployment",
        "plan",
        "source",
        "raw",
        "report",
        "mandatory",
        "preservation",
        "semantic",
    ],
)
def test_r8_raw_global_requires_registered_bound_and_complete_evidence(
    attack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    from types import SimpleNamespace

    from test_candidate_coordinator import route, settings
    from test_composite_pipeline import _compose, _strategy

    from image_correction.candidate_coordinator import CandidateCoordinator
    from image_correction.correction_jobs import CorrectionArtifactKind

    binding, _, _ = _compose(_strategy(), kind="global")
    result = binding.runner(binding.work)
    store, _registry, _authorization, _ = _stored_review_probe(_request("global"))
    # Store and judges are labelled doubles; registry validates the real nested bytes.
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda context: result, lambda: None),),
        settings=replace(settings("sdxl"), allow_global_edit=True),
    )
    active_route = coordinator._routes[0]
    active_route = replace(active_route, capability_id=result.replay_key.capability_id)
    from image_correction.candidate_coordinator import _result_summary

    candidate = result.editor_result.candidate
    store.put("raw", CorrectionArtifactKind.RAW_CANDIDATE, candidate.data)
    report = json.dumps(
        _result_summary(result, composite_artifact_id=None),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    store.put("report", CorrectionArtifactKind.FINAL_REPORT, report)
    record = SimpleNamespace(
        ordinal=0,
        raw_candidate_artifact_id="raw",
        result_artifact_id="report",
        result_sha256=store.records["report"].sha256,
        service_id="sdxl",
        pipeline_status=result.status.value,
        reason_codes=result.reason_codes,
        production_eligible=active_route.production_eligible,
        evaluation_only=active_route.evaluation_only,
        reviewable=True,
    )
    store.candidates_for_job = lambda job: (record,)
    if attack == "deployment":
        coordinator._settings = replace(coordinator._settings, allow_global_edit=False)
    elif attack == "semantic":
        from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

        changed = replace(
            _authorization,
            support_request=replace(
                _authorization.support_request,
                policy=_authorization.support_request.policy.model_copy(
                    update={"preservation_mode": "pixel_exact"}
                ),
            ),
        )
        monkeypatch.setattr(
            ReviewedExecutionRegistry, "for_job_route", lambda self, job, service: changed
        )
    elif attack in {"plan", "source"}:
        key = "plan_sha256" if attack == "plan" else "source_sha256"
        result = result.model_copy(
            update={"replay_key": result.replay_key.model_copy(update={key: "0" * 64})}
        )
    elif attack == "raw":
        store.put("raw", CorrectionArtifactKind.RAW_CANDIDATE, b"tampered")
    elif attack == "report":
        store.put("report", CorrectionArtifactKind.FINAL_REPORT, b"{}")
    elif attack in {"mandatory", "preservation"}:
        payload = result.visual_report.payload
        if attack == "mandatory":
            payload = payload.model_copy(update={"checks": ()})
        else:
            payload = payload.model_copy(update={"preservation_checks": ()})
        result = result.model_copy(
            update={"visual_report": result.visual_report.model_copy(update={"payload": payload})}
        )
    if attack in {"plan", "source", "mandatory", "preservation"}:
        forged_report = json.dumps(
            _result_summary(result, composite_artifact_id=None),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        store.put("report", CorrectionArtifactKind.FINAL_REPORT, forged_report)
        record.result_sha256 = store.records["report"].sha256
    assert coordinator._has_automatic_global_evidence(active_route, 0, result) is (attack == "none")


@pytest.mark.parametrize(
    "attack", ["identity", "text_logo", "collateral_removal", "unedited_count"]
)
def test_semantic_preservation_attack_report_cannot_pass(attack: str) -> None:
    from test_result_gate import gate, visual_report

    from image_correction.result_gate import FinalResultStatus, apply_result_gate

    # Judge doubles report the defect; this proves gate behavior, not live detection.
    decision = apply_result_gate(gate(visual_report(preservation_status="failed")))
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    assert "mandatory_preservation_failed" in decision.reason_codes


def test_semantic_unauthorized_layout_attack_report_cannot_pass() -> None:
    from test_result_gate import gate, visual_report

    from image_correction.result_gate import FinalResultStatus, apply_result_gate

    decision = apply_result_gate(gate(visual_report(severity="blocking")))
    assert decision.status is FinalResultStatus.NOT_COMPLETED
    assert "blocking_new_issue" in decision.reason_codes


def test_missing_preservation_coverage_cannot_pass() -> None:
    from test_result_gate import gate, visual_report

    from image_correction.result_gate import apply_result_gate

    report = visual_report()
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"preservation_checks": ()})}
    )
    decision = apply_result_gate(gate(report))
    assert "verification_preservation_coverage_invalid" in decision.reason_codes


@pytest.mark.parametrize("key", ["preservation_mode", "allow_global_edit", "allow_partial_result"])
def test_policy_schema_requires_explicit_keys(key: str) -> None:
    from image_correction.config import PolicySettings

    data = {
        "preservation_mode": "semantic",
        "allow_global_edit": True,
        "allow_partial_result": False,
    }
    del data[key]
    with pytest.raises(ValueError, match=key):
        PolicySettings.model_validate(data)


@pytest.mark.parametrize(
    "key,value",
    [
        ("outside_support_mode", "invalid"),
        ("outside_support_mode", False),
        ("max_outside_support_change_ratio", float("nan")),
        ("max_outside_support_change_ratio", float("inf")),
        ("max_outside_support_change_ratio", -0.1),
        ("max_outside_support_change_ratio", True),
    ],
)
def test_invalid_route_diagnostic_settings_are_refused(key: str, value: object) -> None:
    from image_correction.config import CorrectionTechnicalVerificationSettings

    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    profile = next(iter(data["correction"]["technical_verification"].values()))
    profile[key] = value
    with pytest.raises(ValueError):
        CorrectionTechnicalVerificationSettings.model_validate(profile)


def test_uncalibrated_gate_schema_is_refused() -> None:
    from image_correction.config import CorrectionTechnicalVerificationSettings

    data = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    profile = next(iter(data["correction"]["technical_verification"].values()))
    profile["outside_support_mode"] = "gate"
    with pytest.raises(ValueError, match="gate requires calibration"):
        CorrectionTechnicalVerificationSettings.model_validate(profile)


def test_m6_rejects_stale_configuration_even_with_permission() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    support = _request("global")
    digest = runtime_config_sha256(resolved)
    replay = support.reviewed_plan.model_copy(
        update={
            "provenance": support.reviewed_plan.provenance.model_copy(
                update={"config_sha256": digest}
            )
        }
    )
    support = replace(
        support, reviewed_plan=replay, evidence=replace(support.evidence, config_sha256=digest)
    )
    store, registry, authorization, _ = _stored_review_probe(support)
    registry._resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "policy": resolved.settings.policy.model_copy(
                    update={"require_same_size": not resolved.settings.policy.require_same_size}
                )
            }
        ),
    )
    with pytest.raises(ReviewedAuthorizationError, match="configuration changed"):
        registry.automatic_global_region_approval(
            "job-1",
            actor_id="actor-1",
            expected_bundle_sha256=store.records["review"].sha256,
            audit_context=authorization.audit_context,
        )


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(
    "structure,expected",
    [
        ("unchanged", "completed"),
        ("lost", "awaiting_candidate_review"),
        ("added", "awaiting_candidate_review"),
        ("missing", "completed_unverified"),
        ("incomplete", "completed_unverified"),
        ("identity", "awaiting_candidate_review"),
        ("layout", "awaiting_candidate_review"),
        ("forged", "needs_review"),
    ],
)
@pytest.mark.asyncio
async def test_r8_automatic_global_completes_through_durable_registry(
    tmp_path: Path,
    native: bool,
    structure: str,
    expected: str,
    review_mode: str = "automatic",
    production_eligible: bool = True,
    evaluation_only: bool = False,
    technical_review: bool = False,
    base_review: bool = False,
) -> None:
    from test_candidate_coordinator import route, settings
    from test_composite_pipeline import _compose, _strategy

    from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode
    from image_correction.correction_jobs import CorrectionJobState
    from image_correction.reference_pipeline import bind_schema_05_request
    from image_correction.visual_composition import ReviewedVisualContext
    from tests.registry_authority_fixtures import request_artifacts, review_registry

    support = _request("global")
    fixture = review_registry(tmp_path, support.reviewed_plan, policy=support.policy)
    with fixture:
        registry, authority = fixture
        store = registry.store
        _, _, original, _ = _stored_review_probe(support)
        assert authority is not None
        request_data, _ = request_artifacts(  # type: ignore[no-untyped-call]
            support.reviewed_plan, original.audit_context, support.source_bytes
        )
        authorization = replace(
            original,
            actor_id="reviewer",
            request_sha256=store.get_job("job-1").request_sha256,
            review_bundle_sha256=authority.review_bundle_sha256,
            visual_context=ReviewedVisualContext.from_reviewed_plan(
                support.reviewed_plan, authority=authority, original_prompt="Fix item"
            ),
        )
        registry.register(
            authorization,
            idempotency_key="auto-global",
            destination_references=bind_schema_05_request(request_data),
        )
        job = store.get_job("job-1")
        for state in (
            CorrectionJobState.QUEUED,
            CorrectionJobState.PLANNING,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.CANDIDATE_QUEUED,
        ):
            job = store.transition("job-1", state, expected_etag=job.etag)
        from test_global_structure import comparison

        from image_correction.correction_pipeline import PipelineStatus
        from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
        from image_correction.result_gate import FinalResultStatus

        strategy = NATIVE_ONLY_PRESERVATION if native else _strategy()
        binding, _, visual = _compose(strategy, kind="global")
        visual.structure = comparison()
        if structure in {"lost", "added"}:
            visual.structure = comparison(
                objects=[
                    {
                        "object_id": "person-1",
                        "description": "Protected person",
                        "source_count": 2 if structure == "lost" else 1,
                        "candidate_count": 1 if structure == "lost" else 2,
                    }
                ]
            )
        elif structure in {"missing", "forged"}:
            visual.structure = None
        elif structure == "incomplete":
            visual.structure = comparison(candidate_inventory_complete=False)
        elif structure in {"identity", "layout"}:
            visual.structure = comparison(
                **{"protected_identity" if structure == "identity" else "layout": "failed"}
            )
        result = binding.runner(binding.work)
        if technical_review or base_review:
            from image_correction.correction_pipeline import _map_final_status
            from image_correction.result_gate import (
                BLOCK_OPTIONAL_CHECKS,
                CandidateExecutionStatus,
                ResultGateInput,
                apply_result_gate,
            )
            from image_correction.technical_verifier import TechnicalOutcome

            technical = result.technical_report
            visual_report = result.visual_report
            assert technical is not None and visual_report is not None
            if technical_review:
                technical = technical.model_copy(update={"outcome": TechnicalOutcome.NEEDS_REVIEW})
            if base_review:
                visual_report = visual_report.model_copy(
                    update={
                        "payload": visual_report.payload.model_copy(
                            update={"uncertainties": ("Synthetic unresolved detail",)}
                        )
                    }
                )
            decision = apply_result_gate(
                ResultGateInput(
                    execution_status=CandidateExecutionStatus.READY,
                    requirements=binding.work.requirements,
                    preservation_goals=binding.work.preservation_goals,
                    preservation_mode="semantic",
                    optional_policy=BLOCK_OPTIONAL_CHECKS,
                    require_global_structure=True,
                    technical_report=technical,
                    visual_report=visual_report,
                )
            )
            result = result.model_copy(
                update={
                    "technical_report": technical,
                    "visual_report": visual_report,
                    "final_decision": decision,
                    "status": _map_final_status(decision.status),
                    "reason_codes": decision.reason_codes,
                }
            )
        if structure == "forged":
            assert result.final_decision is not None
            result = result.model_copy(
                update={
                    "status": PipelineStatus.PASSED_AUTOMATED_CHECKS,
                    "final_decision": result.final_decision.model_copy(
                        update={
                            "status": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
                            "structural_verification": None,
                        }
                    ),
                }
            )
        active_route = replace(
            route("sdxl", lambda context: result, lambda: None),
            capability_id=result.replay_key.capability_id,
            preservation_strategy=strategy.name,
            production_eligible=production_eligible,
            evaluation_only=evaluation_only,
        )
        coordinator = CandidateCoordinator(
            store=store,
            routes=(active_route,),
            settings=replace(
                settings("sdxl", review_mode=CandidateReviewMode(review_mode)),
                allow_global_edit=True,
            ),
        )
        terminal = await coordinator.run_until_pause("job-1", expected_etag=job.etag)
        assert terminal.state.value == expected
        if structure == "unchanged" and expected == "completed":
            assert terminal.reason_code == "candidate_accepted_automatically"
        elif structure == "forged":
            assert terminal.reason_code == "global_structure_evidence_unbound"
        elif expected == "completed_unverified":
            assert terminal.reason_code in result.reason_codes
        records = store.candidates_for_job("job-1")
        assert len(records) == 1
        saved = json.loads(store.read_artifact(records[0].result_artifact_id))
        if structure != "forged":
            record = saved["final_decision"]["structural_verification"]
            assert record["source_sha256"] == result.replay_key.source_sha256
            assert record["candidate_sha256"] == result.editor_result.candidate.descriptor.sha256
            assert record["verdict"] == (
                "unchanged"
                if structure == "unchanged"
                else "unverified"
                if structure in {"missing", "incomplete"}
                else "changed"
            )
            assert saved["reason_codes"] == list(result.reason_codes)
            assert saved["final_decision"]["reason_codes"] == list(result.reason_codes)
            assert record["comparison"] == (
                None if visual.structure is None else visual.structure.model_dump(mode="json")
            )


@given(
    dependency_kind=st.sampled_from(list(RequirementKind)),
    unknown=st.booleans(),
    cyclic=st.booleans(),
)
def test_global_dependency_chain_property(
    dependency_kind: RequirementKind, unknown: bool, cyclic: bool
) -> None:
    from image_correction.global_edits import global_scope_targets

    trusted = ledger(tagged=True)
    root = trusted.requirements[3].model_copy(
        update={"kind": RequirementKind.GLOBAL, "depends_on": ("dep",)}
    )
    dep = trusted.requirements[3].model_copy(
        update={"id": "dep", "kind": dependency_kind, "depends_on": (root.id,) if cyclic else ()}
    )
    requirements = (root,) if unknown else (root, dep)
    targets = global_scope_targets(root.id, requirements)
    allowed = global_requirement_allowed(
        "global", targets, "global", request_permission=True, deployment_permission=True
    )
    assert allowed is (dependency_kind is RequirementKind.GLOBAL and not unknown and not cyclic)
    schema = edit_schema(trusted.model_copy(update={"requirements": requirements}), (0,), policy())
    assert ("whole_image" in schema["properties"]["r0"]["properties"]["action"]["enum"]) is allowed
