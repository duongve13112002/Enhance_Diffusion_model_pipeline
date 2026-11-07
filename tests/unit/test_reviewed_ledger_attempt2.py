"""Tracked CPU contract siblings for both ledger simulation reviews; no inference."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.prompts import PromptFormat
from image_correction.qwen_requirement_provider import _map_qwen_failure
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
)
from image_correction.reviewed_ledger import (
    ReviewedLedgerError,
    require_qwen_failure_proof,
    require_reviewed_negative_operations,
)
from image_correction.reviewed_plan_lineage import decode_lineage
from tests.config_factories import make_requirement_planner_service
from tests.support.reviewed_fork_profile import HUMAN_REVIEWED_PACKET, required_language_fields
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_requirement_planner import ScriptedProvider, invocation
from tests.unit.test_reviewed_fork import (
    QWEN_MODEL_ID,
    _decision,
    _packet,
    _refuse_fork,
    _register,
)
from tests.unit.test_reviewed_ledger_simulation import (
    _attempts,
    _build,
    _envelope,
    _parent,
    _settings,
    _v2,
    fork_reviewed_child,
)

# Test-only forms cover every PM cue and both reviewers' own siblings.
DENIALS = (
    "not blue",
    "isn't blue",
    "that isn't blue",
    "aren't blue",
    "don't add blue",
    "doesn't show blue",
    "without blue",
    "no blue",
    "free of logos",
    "never blue",
    "none blue",
    "nor blue",
    "neither blue",
    "isn\u2019t blue",
    "không màu xanh",
    "chẳng xanh",
    "chưa xanh",
    "đừng xanh",
    "không có xanh",
    "不是蓝色",
    "没蓝色",
    "没有蓝色",
    "别蓝色",
    "无蓝色",
    "非蓝色",
    "no_logo",
    "free_of_logos",
)


def test_attempt2_import_origin() -> None:
    import image_correction
    import image_correction.reviewed_ledger as module

    # The package must load from this checkout's src tree, not from an ambient environment.
    source = (Path(__file__).resolve().parents[2] / "src").resolve()
    assert Path(image_correction.__file__).resolve() == source / "image_correction" / "__init__.py"
    assert Path(module.__file__).resolve() == source / "image_correction" / "reviewed_ledger.py"


def _denial_items(denial: str, *, split: bool) -> list[dict[str, Any]]:
    # Split at the last word/codepoint: leave the marker covered, but launder its
    # denied content as an affirmative attribute. Full form tests overlap scope.
    tail = (
        denial.rsplit(" ", 1)[-1]
        if " " in denial
        else denial.rsplit("_", 1)[-1]
        if "_" in denial
        else denial[-1]
    )
    negative = denial[: -len(tail)].rstrip() if split else denial
    return [
        {"segment": 0, "kind": "entity", "excerpt": "cup"},
        {"segment": 0, "kind": "negative", "excerpt": negative, "depends_on": [0]},
        {"segment": 0, "kind": "attribute", "excerpt": tail, "depends_on": [0]},
    ]


@pytest.mark.parametrize("denial", DENIALS)
def test_every_supported_cue_refuses_split_denied_content(denial: str) -> None:
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unbound"):
        _build(_envelope(f"cup {denial}"), _denial_items(denial, split=True))


@pytest.mark.parametrize("denial", DENIALS)
def test_supported_full_negative_obligations_admit_without_expanding_scope(denial: str) -> None:
    ledger = _build(_envelope(f"cup {denial}"), _denial_items(denial, split=False))
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED


@pytest.mark.parametrize(
    "clause",
    [
        "no logo or text",
        "no logo and text",
        "not without blue",
        "not not blue",
        "no logo, text",
        "không có logo hoặc chữ",
        "不是没有蓝色",
        "无标志和文字",
        "not_only_blue",
        "lacks logos",
        "absent logo",
        "avoid logos",
        "excluding logos",
        "cannot be blue",
    ],
)
def test_ambiguous_or_unsupported_denial_forms_refuse(clause: str) -> None:
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        _build(
            _envelope(f"cup {clause}"),
            [
                {"segment": 0, "kind": "entity", "excerpt": "cup"},
                {"segment": 0, "kind": "negative", "excerpt": clause, "depends_on": [0]},
            ],
            settings=_settings().model_copy(update={"max_atomic_excerpt_units": 16}),
        )


@pytest.mark.parametrize("fmt", [PromptFormat.XML, PromptFormat.JSON, PromptFormat.TAGS])
@pytest.mark.parametrize("denial", ["isn't blue", "không màu xanh", "不是蓝色"])
def test_structural_prompt_wrappers_do_not_hide_negation(fmt: PromptFormat, denial: str) -> None:
    text = f"cup {denial}"
    raw = {
        PromptFormat.XML: f"<request><description>{text}</description></request>",
        PromptFormat.JSON: json.dumps({"description": text}, ensure_ascii=False),
        PromptFormat.TAGS: text,
    }[fmt]
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unbound"):
        _build(_envelope(raw, fmt), _denial_items(denial, split=True))
    assert (
        _build(_envelope(raw, fmt), _denial_items(denial, split=False)).coverage_verdict
        is CoverageVerdict.TRUSTED
    )


@given(st.sampled_from(DENIALS), st.sampled_from(["attribute", "entity", "global", "relation"]))
def test_property_marker_coverage_never_certifies_affirmative_tail(denial: str, kind: str) -> None:
    items = _denial_items(denial, split=True)
    items[-1]["kind"] = kind
    if kind in {"entity", "global"}:
        items[-1].pop("depends_on")
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unbound"):
        _build(_envelope(f"cup {denial}"), items)


@given(st.sampled_from(DENIALS), st.sampled_from(list(EditOperationKind)))
def test_property_overlapping_denied_obligation_only_admits_removal(
    denial: str, operation: EditOperationKind
) -> None:
    original = _envelope(f"cup {denial}")
    ledger = _build(original, _denial_items(denial, split=False))
    denied = next(item for item in ledger.requirements if item.kind is RequirementKind.ATTRIBUTE)
    # Labelled narrow double isolates the operation-scope guard. The full operator
    # test above/below validates real AuditPlans and proves zero child creation.
    plan = cast(
        AuditPlan,
        SimpleNamespace(
            edits=(
                SimpleNamespace(
                    requirement_ids=(denied.id,),
                    operation=operation,
                ),
            )
        ),
    )
    if operation is EditOperationKind.REMOVE:
        require_reviewed_negative_operations(ledger, plan, original=original, settings=_settings())
    else:
        with pytest.raises(ReviewedLedgerError, match="ledger_negative_operation_not_allowed"):
            require_reviewed_negative_operations(
                ledger, plan, original=original, settings=_settings()
            )


@pytest.mark.parametrize("target", ["overlap", "dependent"])
def test_negative_scope_covers_overlap_and_dependency_independently(target: str) -> None:
    items = [
        {"segment": 0, "kind": "entity", "excerpt": "cup"},
        {"segment": 0, "kind": "negative", "excerpt": "not blue", "depends_on": [0]},
        {"segment": 0, "kind": "attribute", "excerpt": "blue"},
        {"segment": 0, "kind": "attribute", "excerpt": "white", "depends_on": [0]},
    ]
    original = _envelope("white cup not blue")
    ledger = _build(original, items)
    requirement = next(
        item
        for item in ledger.requirements
        if item.text == ("blue" if target == "overlap" else "white")
    )
    assert bool(requirement.depends_on) == (target == "dependent")
    plan = cast(
        AuditPlan,
        SimpleNamespace(
            edits=(
                SimpleNamespace(
                    requirement_ids=(requirement.id,),
                    operation=EditOperationKind.ATTRIBUTE,
                ),
            )
        ),
    )
    with pytest.raises(ReviewedLedgerError, match="ledger_negative_operation_not_allowed"):
        require_reviewed_negative_operations(ledger, plan, original=original, settings=_settings())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "denial", ["not blue", "isn't blue", "free of logos", "không màu xanh", "不是蓝色"]
)
async def test_full_clause_overlap_cannot_authorize_forbidden_edit(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, denial: str
) -> None:
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=f"cup {denial}",
        requirements=_denial_items(denial, split=False),
    )
    try:
        plan = copy.deepcopy(h.plan_payload)
        plan["requirements"] = [
            {
                "id": item.id,
                "kind": item.kind.value,
                "text": item.text,
                "source": {"kind": "user_prompt", "ref": "original_prompt", "span": item.text},
                "depends_on": list(item.depends_on),
                "status": "violated" if item.kind is RequirementKind.ATTRIBUTE else "satisfied",
                "observation_type": "not_observed"
                if item.kind is RequirementKind.NEGATIVE
                else "visible",
                "evidence": "Test-owned observation.",
            }
            for item in h.ledger.requirements
        ]
        denied = next(
            item for item in h.ledger.requirements if item.kind is RequirementKind.ATTRIBUTE
        )
        plan["edits"][0].update(
            requirement_ids=[denied.id], change_instruction="Add the denied color or logo."
        )
        _refuse_fork(
            h, _v2(h, proposal, reviewed_plan=plan), "ledger_negative_operation_not_allowed"
        )
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def _terminal_attempts(shape: str) -> tuple[PlannerAttemptEvidence, ...]:
    normal, repair = _attempts()
    succeeded = repair.model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED})
    if shape == "single":
        return (normal.model_copy(update={"outcome": PlannerAttemptOutcome.SUCCEEDED}),)
    if shape == "repair":
        return (normal, succeeded)
    return (
        normal.model_copy(
            update={
                "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                "qwen_failure_code": PlannerQwenFailureCode.INVALID_COMPLETION,
            }
        ),
        succeeded.model_copy(update={"attempt": PlannerAttemptKind.REEVALUATION}),
    )


@given(
    st.sampled_from(["single", "repair", "reevaluation"]),
    st.sampled_from(["terminal", "incomplete", "missing", "trusted"]),
    st.sampled_from(["valid", "no_hash", "wrong_model", "wrong_provider", "fallback"]),
)
def test_property_terminal_proof_binds_exact_untrusted_ledger(
    shape: str, state: str, fault: str
) -> None:
    attempts = _terminal_attempts(shape)
    if fault != "valid":
        updates: dict[str, dict[str, Any]] = {
            "no_hash": {"response_sha256": None},
            "wrong_model": {"model_id": "other"},
            "wrong_provider": {"provider_id": "other"},
            "fallback": {"attempt": PlannerAttemptKind.FALLBACK},
        }
        attempts = (*attempts[:-1], attempts[-1].model_copy(update=updates[fault]))
    original = _envelope("red cup")
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "requirements": []
            if state == "incomplete"
            else [
                {
                    "segment": 0,
                    "kind": "entity",
                    "excerpt": "red cup" if state == "trusted" else "cup",
                }
            ],
        }
    )
    ledger = (
        None
        if state == "missing"
        else ledger_from_planner_payload(
            edit_instruction=False,
            original=original,
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            attempts=attempts,
            max_atomic_excerpt_units=4,
            min_blocking_uncovered_run_units=1,
            max_uncovered_unit_fraction=0.34,
            order_verdicts=None,
        )
    )
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": ledger,
        "attempts": attempts,
        "qwen_provider": "configured_vision",
        "qwen_model": QWEN_MODEL_ID,
    }
    if fault == "valid" and state == "terminal":
        require_qwen_failure_proof(**kwargs)
    else:
        with pytest.raises(ReviewedLedgerError):
            require_qwen_failure_proof(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["single", "repair", "reevaluation"])
async def test_terminal_coverage_survives_operator_registry_and_authority(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    attempts = _terminal_attempts(shape)
    # The edit is not a removal, so the child needs the two-reader authority: a ``required``
    # profile, a person as first reader and a labelled judge double as the second.
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        attempts=attempts,
        terminal_coverage=True,
        language_fields=required_language_fields(),
    )
    try:
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=Judge(),
        )
        record = next(
            item
            for item in h.runtime.store.artifacts_for_job(result.child_job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        lineage = decode_lineage(h.runtime.store.read_artifact(record.artifact_id))
        assert lineage.ledger_review is not None
        assert lineage.ledger_review.parent_attempts == attempts
        assert _register(h, _decision(h, result.child_job_id, "terminal")) == (
            "authorization-terminal",
            True,
        )
        stored = h.composition.registry.resolve("authorization-terminal", actor_id="actor-1")
        assert stored is not None
        assert h.composition.registry.resolve_authority(stored).job_id == result.child_job_id
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["single", "repair", "reevaluation"])
async def test_real_planner_terminal_sequences_match_admission(shape: str) -> None:
    reply = json.dumps(
        {
            "contract_version": "3",
            "requirements": [{"segment": 0, "kind": "entity", "excerpt": "cup"}],
        }
    )
    outputs: list[str | PlannerProviderError] = [reply]
    if shape == "repair":
        outputs.insert(0, "invalid JSON")
    elif shape == "reevaluation":
        outputs.insert(
            0,
            PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256="b" * 64,
                qwen_failure_code=PlannerQwenFailureCode.INVALID_COMPLETION,
            ),
        )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert planned.ledger.status is LedgerStatus.COMPLETE
    assert planned.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    require_qwen_failure_proof(
        reason_codes=("planner_incomplete",),
        ledger=planned.ledger,
        attempts=planned.ledger.planner_attempts,
        qwen_provider=provider.descriptor.provider_id,
        qwen_model=provider.descriptor.model_id,
    )
    assert len(provider.calls) == (1 if shape == "single" else 2)
    assert service.snapshot().active == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["model_id", "provider_id"])
async def test_real_planner_does_not_relabel_foreign_completion_identity(field: str) -> None:
    class ForeignCompletionProvider(ScriptedProvider):
        async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
            completion = await super().complete(**kwargs)
            return completion.model_copy(update={field: "foreign-model-or-provider"})

    provider = ForeignCompletionProvider(PlannerProviderKind.LOCAL, ["{}", "{}"])
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert all(
        item.qwen_failure_code is PlannerQwenFailureCode.MODEL_MISMATCH
        for item in planned.ledger.planner_attempts
    )
    with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
        require_qwen_failure_proof(
            reason_codes=("planner_incomplete",),
            ledger=planned.ledger,
            attempts=planned.ledger.planner_attempts,
            qwen_provider=provider.descriptor.provider_id,
            qwen_model=provider.descriptor.model_id,
        )
    assert service.snapshot().active == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["service_unavailable", "deadline_exceeded", "transport_error"])
async def test_real_planner_infrastructure_never_proves_qwen_output(code: str) -> None:
    outcome = _map_qwen_failure(code)
    failure = PlannerProviderError(
        outcome,
        qwen_failure_code=PlannerQwenFailureCode.SERVICE_UNAVAILABLE
        if code == "service_unavailable"
        else None,
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [failure, failure])
    service = make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    planned = await service.plan(invocation(raw="red cup"))
    assert all(item.response_sha256 is None for item in planned.ledger.planner_attempts)
    with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
        require_qwen_failure_proof(
            reason_codes=("planner_incomplete",),
            ledger=planned.ledger,
            attempts=planned.ledger.planner_attempts,
            qwen_provider=provider.descriptor.provider_id,
            qwen_model=provider.descriptor.model_id,
        )
    assert service.snapshot().active == 0


@pytest.mark.parametrize("code", [*PlannerQwenFailureCode, None])
@pytest.mark.parametrize("hashed", [False, True])
def test_every_qwen_response_failure_requires_output_proof(
    code: PlannerQwenFailureCode | None, hashed: bool
) -> None:
    attempts = tuple(
        item.model_copy(
            update={
                "outcome": _map_qwen_failure("transport_error" if code is None else code.value),
                "qwen_failure_code": code,
                "response_sha256": "a" * 64 if hashed else None,
                "attempt": PlannerAttemptKind.NORMAL if i == 0 else PlannerAttemptKind.REEVALUATION,
            }
        )
        for i, item in enumerate(_attempts())
    )
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": None,
        "attempts": attempts,
        "qwen_provider": "configured_vision",
        "qwen_model": QWEN_MODEL_ID,
    }
    if hashed and code in {
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
        PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
    }:
        require_qwen_failure_proof(**kwargs)
    else:
        with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
            require_qwen_failure_proof(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    [
        PlannerQwenFailureCode.SERVICE_UNAVAILABLE,
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
    ],
)
async def test_response_free_parent_refuses_before_child_creation(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    code: PlannerQwenFailureCode,
) -> None:
    attempts = tuple(
        item.model_copy(
            update={
                "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                "qwen_failure_code": code,
                "response_sha256": None,
                "attempt": PlannerAttemptKind.NORMAL if i == 0 else PlannerAttemptKind.REEVALUATION,
            }
        )
        for i, item in enumerate(_attempts())
    )
    h, proposal = await _parent(project_tmp, project_root, monkeypatch, attempts=attempts)
    try:
        _refuse_fork(h, _v2(h, proposal), "ledger_qwen_attempts_not_exhausted")
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_reviewer_corrected_ledger_cannot_name_configured_qwen(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(
            h,
            _v2(
                h,
                proposal,
                ledger_source="reviewer_corrected",
                plan_source="reviewer_corrected",
                planner_model_id=QWEN_MODEL_ID,
            ),
            "reviewed fork lineage is invalid",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_v1_fork_refuses_untrusted_ledger_at_first_gate(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, _ = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(
            h,
            _packet(
                h,
                "legacy-untrusted",
                plan_source="stronger_model_simulation",
                planner_provider_id="codex-replay",
                planner_model_id="gpt-6.1-sol",
            ),
            "a failed parent without a trusted ledger cannot be forked",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_global_requirement_does_not_grant_global_edit_permission(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        requirements=[{"segment": 0, "kind": "global", "excerpt": "red cup"}],
    )
    try:
        assert not h.parent_request.policy.allow_global_edit
        # A global obligation can participate in a valid reviewed local plan.
        result = fork_reviewed_child(
            h.composition, _v2(h, proposal), evaluated_at=datetime.now(UTC)
        )
        _register(h, _decision(h, result.child_job_id, "global-context"))
        assert h.composition.registry.resolve("authorization-global-context", actor_id="actor-1")
        plan = copy.deepcopy(h.plan_payload)
        plan["edits"][0].update(operation="global", target_entity_ids=[])
        plan["entities"] = []
        plan["regions"][0].update(
            kind="global", target_entity_ids=[], sam_text=None, selection=None, box_xyxy_norm=None
        )
        with pytest.raises(ValueError, match="global edits require trusted global-edit permission"):
            AuditPlan.validate_payload(
                plan,
                context=AuditPlanValidationContext(
                    original_prompt=h.parent_request.original_prompt, policy=CorrectionPolicy()
                ),
            )
        assert AuditPlan.validate_payload(
            plan,
            context=AuditPlanValidationContext(
                original_prompt=h.parent_request.original_prompt,
                policy=CorrectionPolicy(allow_global_edit=True),
            ),
        )
        _refuse_fork(
            h,
            _v2(h, proposal, "global-denied", reviewed_plan=plan),
            "reviewed plan is invalid for the child request",
        )
    finally:
        await h.runtime.close()


@pytest.mark.parametrize("case", ["C03", "json-lake"])
def test_wp8_global_context_has_no_ledger_permission_gate(case: str) -> None:
    # Exact public fixture text, not an asserted corrected WP8 evaluation result.
    if case == "C03":
        text = '{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}'
        items = [
            {"segment": 1, "kind": "entity", "excerpt": "mountains"},
            {"segment": 1, "kind": "event", "excerpt": "reflected clearly", "depends_on": [0]},
            {"segment": 1, "kind": "relation", "excerpt": "in the lake", "depends_on": [3]},
            {"segment": 1, "kind": "entity", "excerpt": "lake"},
        ]
    else:
        text = '{"scene":"white house by a mountain lake","weather":"snowy winter day"}'
        items = [
            {"segment": 0, "kind": "global", "excerpt": "white house"},
            {"segment": 0, "kind": "global", "excerpt": "by a mountain lake"},
            {"segment": 1, "kind": "global", "excerpt": "snowy winter day"},
        ]
    ledger = _build(_envelope(text, PromptFormat.JSON), items, policy=CorrectionPolicy())
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert any(item.kind is RequirementKind.GLOBAL for item in ledger.requirements)
