"""CPU replay/contract checks for the decision-142 admission allowlist."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.config import RequirementPlannerSettings, load_runtime_settings
from image_correction.contracts import CorrectionPolicy, CorrectionRequestV06
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    OperatorReviewError,
    ReviewedForkPacketFile,
    ReviewedForkResult,
    ReviewedReferenceImage,
)
from image_correction.correction_review_operator import (
    fork_reviewed_child as _fork_reviewed_child,
)
from image_correction.correction_runtime import planning_request
from image_correction.evaluation_replay import PlannerEvidenceSource
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    planner_segments,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    construct_reviewed_ledger,
    request_prompt_envelopes,
    require_qwen_failure_proof,
    require_reviewed_negative_operations,
)
from image_correction.reviewed_plan_lineage import (
    LEDGER_LINEAGE_MEDIA_TYPE,
    decode_lineage,
    encode_lineage,
)
from tests.support.reviewed_fork_profile import affirmative_items, required_language_fields
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_correction_runtime import gate_invocation
from tests.unit.test_language_fields_runtime import Judge, settings_with
from tests.unit.test_reviewed_fork import (
    QWEN_ALIAS,
    QWEN_MODEL_ID,
    STALE_READER_MESSAGE,
    _artifact_identity,
    _decision,
    _Harness,
    _packet,
    _planned_parent,
    _reference_bundle,
    _register,
    _write,
)

# The simulated planner identity the default `_v2` packet names; the committed profiles keep
# `language_fields.mode: off` (removal-only), so a non-removal fork needs this required profile.
# The profile validator accepts only configured VLM providers (local, claude, gemini), so the
# simulation is named as a model served by the `local` provider.
SIMULATION_IDENTITY = ("local", "gpt-6.1-sol")
SIMULATION_FIELDS = required_language_fields(authority=[SIMULATION_IDENTITY])


def _refuse_fork(h: _Harness, packet: ReviewedForkPacketFile, match: str) -> None:
    """A refused fork raises before any child job or authorization exists (judge double)."""

    with pytest.raises(OperatorReviewError, match=match):
        fork_reviewed_child(
            h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
    assert h.runtime.store.get_job(packet.child_job_id) is None


def _settings() -> RequirementPlannerSettings:
    value = load_runtime_settings(
        "configs/dev.yaml", Path(__file__).resolve().parents[2]
    ).settings.requirement_planner
    assert value is not None
    return value


def fork_reviewed_child(
    composition: CorrectionProductionComposition,
    packet: ReviewedForkPacketFile,
    *,
    evaluated_at: datetime,
    second_reader: Any = None,
) -> ReviewedForkResult:
    result = _fork_reviewed_child(
        composition, packet, evaluated_at=evaluated_at, second_reader=second_reader
    )
    assert isinstance(result, ReviewedForkResult)
    return result


def _envelope(text: str, fmt: PromptFormat = PromptFormat.NATURAL_LANGUAGE) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original-prompt", role=PromptRole.ORIGINAL, raw_content=text, declared_format=fmt
    )


def _proposal(
    original: PromptEnvelope,
    requirements: object,
    *,
    enhanced: PromptEnvelope | None = None,
    coverage_complete: bool = True,
    **extras: Any,
) -> ReviewedLedgerProposal:
    # Labelled current-model fixture declarations, never evidence inferred from prose.
    if isinstance(requirements, (list, tuple)):
        requirements = [
            {
                "atomic": True,
                **({"depends_on": []} if item.get("kind") not in {"entity", "global"} else {}),
                **item,
            }
            if isinstance(item, dict)
            else item
            for item in requirements
        ]
    return ReviewedLedgerProposal.model_validate(
        {
            "schema_version": "reviewed-ledger-proposal-v1",
            "original_prompt_id": original.prompt_id,
            "original_prompt_sha256": original.sha256,
            "enhanced_prompt_id": None if enhanced is None else enhanced.prompt_id,
            "enhanced_prompt_sha256": None if enhanced is None else enhanced.sha256,
            "payload": {
                "contract_version": "3",
                "coverage_complete": coverage_complete,
                "requirements": requirements,
            },
            **extras,
        }
    )


def _build(
    original: PromptEnvelope,
    requirements: object,
    *,
    settings: RequirementPlannerSettings | None = None,
    policy: CorrectionPolicy | None = None,
    enhanced: PromptEnvelope | None = None,
    coverage_complete: bool = True,
) -> RequirementLedger:
    return construct_reviewed_ledger(
        _proposal(original, requirements, enhanced=enhanced, coverage_complete=coverage_complete),
        original=original,
        enhanced=enhanced,
        settings=_settings() if settings is None else settings,
        policy=CorrectionPolicy() if policy is None else policy,
        provider_id="codex-replay",
    )


def _attempts(
    model: str = QWEN_MODEL_ID, provider: str = LOCAL_PLANNER_PROVIDER_ID
) -> tuple[PlannerAttemptEvidence, ...]:
    return tuple(
        PlannerAttemptEvidence(
            provider_id=provider,
            model_id=model,
            attempt=kind,
            outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
            response_sha256="a" * 64,
        )
        for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR)
    )


async def _parent(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    absent: bool = False,
    attempts: tuple[PlannerAttemptEvidence, ...] | None = None,
    codes: tuple[str, ...] = ("planner_incomplete",),
    text: str = "red cup",
    requirements: object | None = None,
    terminal_coverage: bool = False,
    fmt: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
    language_fields: dict[str, Any] | None = None,
    judge_store_reader: bool = False,
) -> tuple[_Harness, ReviewedLedgerProposal]:
    """New test-owned durable failure, never rewritten historical/live evidence.

    ``language_fields`` (see ``tests/support/reviewed_fork_profile.py``) turns the structure check
    on; the default requirement then carries the checked polarity field. ``judge_store_reader``
    selects the labelled test-only judge-reader variant (``judge_reader_fork_variant_test_only``).
    """
    h = await _planned_parent(
        project_tmp,
        project_root,
        monkeypatch,
        mode="fail",
        language_fields=language_fields,
        judge_store_reader=judge_store_reader,
    )
    original = _envelope(text, fmt)
    payload = h.parent_request.model_dump(mode="python")
    payload.update(
        request_id="ledger-parent", original_prompt=text, output_dir=f"{h.run_root}/ledger-parent"
    )
    payload["prompt_evidence"]["original"].update(
        sha256=original.sha256,
        declared_format=original.declared_format.value,
        detected_format=original.detected_format.value,
        parse_status=original.parse_status.value,
        parser_revision=original.parser_revision,
        source_locator_count=len(original.source_locators),
        diagnostic_codes=tuple(item.code for item in original.diagnostics),
    )
    request = CorrectionRequestV06.model_validate(payload)
    original, enhanced = request_prompt_envelopes(request)
    default_items = [{"segment": 0, "kind": "attribute", "excerpt": text}]
    proposed = _proposal(
        original,
        (
            affirmative_items(default_items)
            if language_fields is not None and language_fields["mode"] == "required"
            else default_items
        )
        if requirements is None
        else requirements,
    )
    planner = h.resolved.settings.requirement_planner
    assert planner is not None
    ledger = construct_reviewed_ledger(
        proposed,
        original=original,
        enhanced=enhanced,
        settings=planner,
        policy=request.policy,
        provider_id=SIMULATION_IDENTITY[0],
    )
    incomplete = build_structured_requirement_ledger(original, enhanced)
    incomplete = type(incomplete).model_validate(
        {
            **incomplete.model_dump(mode="python"),
            "planner_attempts": _attempts() if attempts is None else attempts,
        }
    )
    if terminal_coverage:
        incomplete = ledger_from_planner_payload(
            edit_instruction=False,
            original=original,
            enhanced=enhanced,
            payload=RequirementPlannerPayload.model_validate(
                {
                    "contract_version": "3",
                    "coverage_complete": False,
                    "requirements": [
                        {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True}
                    ],
                }
            ),
            extraction_method=ExtractionMethod.LOCAL,
            provider_id=LOCAL_PLANNER_PROVIDER_ID,
            attempts=incomplete.planner_attempts,
            order_verdicts=None,
        )
        assert incomplete.status is LedgerStatus.NEEDS_REVIEW
        assert incomplete.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    outcome = PreEditorOutcome(
        status=PreEditorStatus.NEEDS_REVIEW,
        request_id=request.request_id,
        reason_codes=codes,
        ledger=None if absent else incomplete,
        ledger_sha256=None if absent else incomplete.sha256,
        planner_attempts=incomplete.planner_attempts if absent else (),
    )
    submission = h.runtime.submit(
        request,
        actor_id="actor-1",
        source_bytes=h.source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="ledger-parent",
        evaluated_at=datetime.now(UTC),
    )
    store = h.runtime.store
    job = store.transition(
        request.request_id, CorrectionJobState.PLANNING, expected_etag=submission.job.etag
    )
    evidence, _ = store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        outcome.model_dump_json().encode(),
    )
    store.transition(
        job.job_id,
        CorrectionJobState.NEEDS_REVIEW,
        expected_etag=job.etag,
        reason_code="planning_requires_review",
    )
    invocation = gate_invocation(project_tmp, planning_request(request), h.source)
    plan = (
        ScriptedAuditor()
        .audit(replace(invocation.audit, trusted_requirement_ledger=ledger))
        .plan.model_dump(mode="json")
    )
    h.parent_id, h.parent_request, h.evidence_sha256 = job.job_id, request, evidence.sha256
    h.ledger, h.plan_payload = ledger, plan
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    return h, proposed


def _v2(
    h: _Harness, proposal: ReviewedLedgerProposal, name: str = "ledger-child", **changes: Any
) -> ReviewedForkPacketFile:
    values: dict[str, Any] = {
        "schema_version": "correction-reviewed-fork-v2",
        "reviewed_ledger": proposal,
        "ledger_source": "stronger_model_simulation",
        "plan_source": "stronger_model_simulation",
        "planner_provider_id": SIMULATION_IDENTITY[0],
        "planner_model_id": SIMULATION_IDENTITY[1],
    }
    values.update(changes)
    return _packet(h, name, **values)


@pytest.mark.parametrize(
    "text,excerpt",
    [
        ("red\u00a0cup", "red cup"),
        ("red\u200bcup", "red cup"),
        ("“red cup”", '"red cup"'),
        ("red_cup", "red cup"),
        ("Red cup", "red cup"),
    ],
)
def test_reviewed_excerpts_are_verbatim(text: str, excerpt: str) -> None:
    original = _envelope(text)
    with pytest.raises(ReviewedLedgerError, match="ledger_excerpt_not_exact"):
        _build(original, [{"segment": 0, "kind": "entity", "excerpt": excerpt}])
    assert (
        original.raw_content == text
        and original.sha256 == hashlib.sha256(text.encode()).hexdigest()
    )


@pytest.mark.parametrize(
    "fmt,text,excerpt",
    [
        (
            PromptFormat.XML,
            "<request><object>umbrella</object></request>",
            "<object>umbrella</object>",
        ),
        (PromptFormat.JSON, '{"object":"umbrella"}', '"umbrella"'),
    ],
)
def test_markup_delimiters_cannot_be_proposal_spans(
    fmt: PromptFormat, text: str, excerpt: str
) -> None:
    with pytest.raises(
        ReviewedLedgerError, match=r"ledger_excerpt_not_exact|ledger_segment_invalid"
    ):
        _build(_envelope(text, fmt), [{"segment": 0, "kind": "entity", "excerpt": excerpt}])


@pytest.mark.parametrize(
    "fmt,text",
    [
        (PromptFormat.XML, "<request><object>umbrella</object></request>"),
        (PromptFormat.JSON, '{"object":"umbrella"}'),
        (PromptFormat.TAGS, "red_cup, blue_plate"),
        (PromptFormat.NATURAL_LANGUAGE, "cốc gỗ"),
        (PromptFormat.NATURAL_LANGUAGE, "蓝色杯"),
    ],
)
def test_prompt_formats_use_production_segmentation(fmt: PromptFormat, text: str) -> None:
    original = _envelope(text, fmt)
    items = [
        {"segment": s.index, "kind": "entity", "excerpt": s.text}
        for s in planner_segments(original)
        if s.declared_kind is None
    ]
    ledger = _build(original, items)
    assert (
        ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.TRUSTED
    )
    assert all(
        original.raw_content[r.source.start : r.source.end] == r.source.excerpt
        for r in ledger.requirements
    )


@pytest.mark.parametrize(
    "text", ["一只放在木桌上的蓝色陶瓷杯", "a uniformed person wearing a peaked cap"]
)
def test_every_reviewed_item_must_be_atomic(text: str) -> None:
    with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
        _build(
            _envelope(text), [{"segment": 0, "kind": "entity", "excerpt": text, "atomic": False}]
        )
    # A small atomic sibling must not launder a catch-all into a complete segment.
    with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
        _build(
            _envelope(text),
            [
                {"segment": 0, "kind": "entity", "excerpt": text, "atomic": False},
                {"segment": 0, "kind": "entity", "excerpt": text[0]},
            ],
        )


@pytest.mark.parametrize(
    "text,excerpt",
    [
        ("three children", "children"),
        ("gold circular eight-ray emblem", "emblem"),
        ("red mug, blue plate", "red mug"),
    ],
)
def test_quantity_modifiers_and_segments_cannot_be_omitted(text: str, excerpt: str) -> None:
    with pytest.raises(
        ReviewedLedgerError, match=r"ledger_planner_validation_failed|ledger_coverage_not_trusted"
    ):
        _build(
            _envelope(text),
            [{"segment": 0, "kind": "entity", "excerpt": excerpt}],
            coverage_complete=False,
        )


def test_negation_requires_negative_kind_and_entity_anchor() -> None:
    original = _envelope("not blue")
    # The lexicon-based `ledger_negation_unbound` refusal left with the cue lexicon (decision 588):
    # the build reads no word, so a negation typed as an attribute builds and the checked
    # polarity field plus the second reader decide authority (pinned in the attempt tests).
    attributed = _build(original, [{"segment": 0, "kind": "attribute", "excerpt": "not blue"}])
    assert [item.kind.value for item in attributed.requirements] == ["attribute"]
    negative = _build(original, [{"segment": 0, "kind": "negative", "excerpt": "not blue"}])
    assert negative.requirements[0].depends_on == ()
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "negative", "excerpt": "not blue", "depends_on": [1]},
            {"segment": 0, "kind": "entity", "excerpt": "blue"},
        ],
    )
    assert ledger.requirements[0].depends_on or ledger.requirements[1].depends_on


@pytest.mark.parametrize(
    "extra",
    [
        {"id": "req_forged"},
        {"status": "complete"},
        {"coverage_verdict": "trusted"},
        {"depends_on": [0]},
        {"depends_on": [1]},
    ],
)
def test_supplied_authority_and_invalid_graph_are_rejected(extra: Any) -> None:
    with pytest.raises(ValidationError):
        _proposal(
            _envelope("red cup"), [{"segment": 0, "kind": "entity", "excerpt": "red cup", **extra}]
        )


def test_dependency_cycles_are_rejected() -> None:
    with pytest.raises(ValidationError, match="binding cycle"):
        _proposal(
            _envelope("red cup"),
            [
                {"segment": 0, "kind": "attribute", "excerpt": "red", "depends_on": [1]},
                {"segment": 0, "kind": "entity", "excerpt": "cup", "depends_on": [0]},
            ],
        )


def test_global_policy_and_prompt_identity_are_immutable() -> None:
    original = _envelope("red cup")
    proposal = _proposal(original, [{"segment": 0, "kind": "global", "excerpt": "red cup"}])
    for field, value in [
        ("original_prompt_id", "other"),
        ("original_prompt_sha256", "0" * 64),
        ("enhanced_prompt_id", "other"),
    ]:
        with pytest.raises(ReviewedLedgerError, match="ledger_prompt_identity_mismatch"):
            construct_reviewed_ledger(
                proposal.model_copy(update={field: value}),
                original=original,
                enhanced=None,
                settings=_settings(),
                policy=CorrectionPolicy(),
                provider_id="codex-replay",
            )
    assert (
        _build(
            original, proposal.payload.model_dump(mode="python")["requirements"]
        ).coverage_verdict
        is CoverageVerdict.TRUSTED
    )
    assert (
        _build(
            original,
            [{"segment": 0, "kind": "global", "excerpt": "red cup"}],
            policy=CorrectionPolicy(allow_global_edit=True),
        ).coverage_verdict
        is CoverageVerdict.TRUSTED
    )


def test_model_atomic_declaration_changes_admission_without_a_width_setting() -> None:
    original = _envelope("red ceramic cup")
    items = [{"segment": 0, "kind": "entity", "excerpt": original.raw_content}]
    assert _build(original, items).status is LedgerStatus.COMPLETE
    with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
        _build(original, [{**items[0], "atomic": False}])


@given(
    st.text(alphabet="abcde杯桌蓝色ốỗ", min_size=1, max_size=3),
    st.text(alphabet="abcde杯桌蓝色ốỗ", min_size=1, max_size=3),
)
def test_property_admitted_spans_are_exact_and_ids_are_deterministic(left: str, right: str) -> None:
    # Distinct prefixes prevent ambiguous duplicate/sub-string location. Every
    # generated example must admit; a refusal is an actual property failure.
    left, right = f"ä{left}", f"ö{right}"
    original = _envelope(f"{left} {right}")
    items = [
        {"segment": 0, "kind": "entity", "excerpt": left},
        {"segment": 0, "kind": "entity", "excerpt": right},
    ]
    ledger = _build(original, items)
    assert ledger == _build(original, items)
    assert (
        ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.TRUSTED
    )
    for item in ledger.requirements:
        assert (
            original.raw_content[item.source.start : item.source.end]
            == item.text
            == item.source.excerpt
        )
        assert item.source.prompt_sha256 == original.sha256


@given(
    st.integers(min_value=0, max_value=3),
    st.sampled_from(["correct", "other"]),
    st.sampled_from(list(PlannerAttemptOutcome)),
    st.booleans(),
    st.sampled_from(list(PlannerQwenFailureCode)),
)
def test_property_qwen_failure_allowlist(
    attempt_count: int,
    identity: str,
    outcome: PlannerAttemptOutcome,
    hashed: bool,
    failure_code: PlannerQwenFailureCode,
) -> None:
    normal = _attempts(model=QWEN_MODEL_ID if identity == "correct" else "other")
    attempts = tuple(
        item.model_copy(
            update={
                "outcome": outcome,
                "response_sha256": "a" * 64 if hashed else None,
                "qwen_failure_code": failure_code
                if outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                else None,
                "attempt": PlannerAttemptKind.REEVALUATION
                if index == 1 and outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                else item.attempt,
            }
        )
        for index, item in enumerate(normal[:attempt_count])
    )
    if attempt_count == 3:
        attempts += (normal[0].model_copy(update={"attempt": PlannerAttemptKind.FALLBACK}),)
    admitted = (
        attempt_count == 2
        and identity == "correct"
        and hashed
        and outcome
        in {
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            PlannerAttemptOutcome.SCHEMA_FAILURE,
            PlannerAttemptOutcome.DOMAIN_FAILURE,
            PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        }
        and (
            outcome is not PlannerAttemptOutcome.RESPONSE_FAILURE
            or failure_code
            in {
                PlannerQwenFailureCode.INVALID_COMPLETION,
                PlannerQwenFailureCode.TRUNCATED_RESPONSE,
                PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
                PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
            }
        )
    )
    if admitted:
        require_qwen_failure_proof(
            reason_codes=("planner_incomplete",),
            ledger=None,
            attempts=attempts,
            qwen_provider="configured_vision",
            qwen_model=QWEN_MODEL_ID,
        )
    else:
        with pytest.raises(ReviewedLedgerError):
            require_qwen_failure_proof(
                reason_codes=("planner_incomplete",),
                ledger=None,
                attempts=attempts,
                qwen_provider="configured_vision",
                qwen_model=QWEN_MODEL_ID,
            )


@pytest.mark.parametrize("code", list(PlannerQwenFailureCode))
def test_mismatched_response_cannot_prove_configured_qwen(code: PlannerQwenFailureCode) -> None:
    attempts = tuple(
        PlannerAttemptEvidence.model_validate(
            {
                **item.model_dump(mode="python"),
                "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
                "attempt": PlannerAttemptKind.NORMAL
                if index == 0
                else PlannerAttemptKind.REEVALUATION,
                "qwen_failure_code": code,
            }
        )
        for index, item in enumerate(_attempts())
    )
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": None,
        "attempts": attempts,
        "qwen_provider": "configured_vision",
        "qwen_model": QWEN_MODEL_ID,
    }
    if code in {
        PlannerQwenFailureCode.MODEL_MISMATCH,
        PlannerQwenFailureCode.SERVICE_UNAVAILABLE,
        PlannerQwenFailureCode.OTHER_QWEN_FAILURE,
    }:
        with pytest.raises(ReviewedLedgerError, match="ledger_qwen_attempts_not_exhausted"):
            require_qwen_failure_proof(**kwargs)
    else:
        require_qwen_failure_proof(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("absent", [False, True])
async def test_replacement_survives_registration_and_registry_execution(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, absent: bool
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, absent=absent, language_fields=SIMULATION_FIELDS
    )
    try:
        before = _artifact_identity(h, h.parent_id)
        packet = _v2(h, proposal)
        result = fork_reviewed_child(
            h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
        record = next(
            r
            for r in h.runtime.store.artifacts_for_job(result.child_job_id)
            if r.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        assert record.media_type == LEDGER_LINEAGE_MEDIA_TYPE
        lineage = decode_lineage(h.runtime.store.read_artifact(record.artifact_id))
        assert encode_lineage(lineage) == h.runtime.store.read_artifact(record.artifact_id)
        assert (
            lineage.parent.ledger_sha256 is None
            if absent
            else lineage.parent.ledger_sha256 != h.ledger.sha256
        )
        assert lineage.ledger_review is not None
        assert lineage.ledger_review.child_ledger_sha256 == h.ledger.sha256
        assert _artifact_identity(h, h.parent_id) == before
        assert not fork_reviewed_child(
            h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
        ).created
        assert _register(h, _decision(h, result.child_job_id, "ledger")) == (
            "authorization-ledger",
            True,
        )
        stored = h.composition.registry.resolve("authorization-ledger", actor_id="actor-1")
        assert stored is not None
        assert (
            stored.support_request.reviewed_plan.provenance.evidence_source
            is PlannerEvidenceSource.AGENT_SIMULATION
        )
        assert stored.visual_context.requirement_kinds == tuple(
            (r.id, r.kind) for r in h.ledger.requirements
        )
        assert h.composition.registry.resolve_authority(stored).job_id == result.child_job_id
        artifacts = type(h.runtime.store).artifacts_for_job
        with monkeypatch.context() as scope:
            scope.setattr(
                type(h.runtime.store),
                "artifacts_for_job",
                lambda store, job_id: tuple(
                    r
                    for r in artifacts(store, job_id)
                    if job_id != result.child_job_id
                    or r.kind is not CorrectionArtifactKind.PLANNING_EVIDENCE
                ),
            )
            with pytest.raises(ReviewedAuthorizationError, match="lineage or current settings"):
                h.composition.registry.resolve("authorization-ledger", actor_id="actor-1")
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def test_model_coverage_declaration_controls_admission_without_a_threshold() -> None:
    original = _envelope("red cup")
    items = [{"segment": 0, "kind": "entity", "excerpt": "cup"}]
    with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
        _build(original, items, coverage_complete=False)
    permissive = _settings().model_copy(update={})
    assert _build(original, items, settings=permissive).coverage_verdict is CoverageVerdict.TRUSTED
    with pytest.raises(ReviewedLedgerError, match="ledger_planner_validation_failed"):
        _build(
            original,
            items,
            settings=permissive.model_copy(update={}),
            coverage_complete=False,
        )


@pytest.mark.asyncio
async def test_repeated_invalid_proposals_leave_no_files(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        packet = _v2(h, proposal.model_copy(update={"original_prompt_sha256": "0" * 64}))
        before = tuple(sorted(str(p.relative_to(h.root)) for p in h.root.rglob("*") if p.is_file()))
        for _ in range(50):
            _refuse_fork(h, packet, "ledger_prompt_identity_mismatch")
        after = tuple(sorted(str(p.relative_to(h.root)) for p in h.root.rglob("*") if p.is_file()))
        assert before == after
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_negative_dependency_never_overrides_model_affirmative_anchor(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, _ = await _parent(project_tmp, project_root, monkeypatch, text="blue")
    try:
        original = _envelope("not blue")
        # Each model item keeps its own declared polarity despite a dependency edge.
        fields_settings = settings_with(**SIMULATION_FIELDS).model_copy(update={})
        ledger = _build(
            original,
            affirmative_items(
                [
                    {
                        "segment": 0,
                        "kind": "negative",
                        "excerpt": "not blue",
                        "depends_on": [1],
                        "polarity": "negative",
                        "negation_quote": "not blue",
                    },
                    {"segment": 0, "kind": "entity", "excerpt": "blue"},
                ]
            ),
            settings=fields_settings,
        )
        plan = copy.deepcopy(h.plan_payload)
        anchor = next(r for r in ledger.requirements if r.kind.value == "entity")
        plan["requirements"][0].update(
            id=anchor.id,
            text=anchor.text,
            kind="entity",
            source={"kind": "user_prompt", "ref": "original_prompt", "span": anchor.text},
        )
        plan["edits"][0]["requirement_ids"] = [anchor.id]
        parsed = AuditPlan.validate_payload(
            plan,
            context=AuditPlanValidationContext(
                original_prompt=original.raw_content, policy=CorrectionPolicy()
            ),
        )
        require_reviewed_negative_operations(
            ledger,
            parsed,
            original=original,
            settings=fields_settings,
            authority=ReviewedAuthority(
                produced_by=SIMULATION_IDENTITY,
                human_reviewed=False,
                second_reader_affirmed=True,
            ),
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["attempt_missing", "wrong_model", "wrong_provider", "nonplanner", "wrong_sequence"]
)
async def test_parent_proof_refusals_create_zero_children(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    attempts = _attempts()
    codes = ("planner_incomplete",)
    if kind == "attempt_missing":
        attempts = attempts[:1]
    if kind == "wrong_model":
        attempts = _attempts(model="other")
    if kind == "wrong_provider":
        attempts = _attempts(provider="other")
    if kind == "nonplanner":
        codes = ("source_image_corrupt",)
    if kind == "wrong_sequence":
        attempts = tuple(reversed(attempts))
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, attempts=attempts, codes=codes
    )
    try:
        _refuse_fork(
            h,
            _v2(h, proposal),
            r"ledger_qwen_attempts_not_exhausted|ledger_parent_failure_not_allowed"
            r"|another Qwen model",
        )
        assert h.runtime.store.authorization_for_job_route(h.parent_id, "sdxl-images-edit") is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_packet_version_replay_and_plan_reconciliation(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        valid = _v2(h, proposal)
        raw = valid.model_dump(mode="json")
        raw["schema_version"] = "correction-reviewed-fork-v1"
        with pytest.raises(ValidationError, match="v2 packet"):
            type(valid).model_validate(raw)
        _refuse_fork(
            h, valid.model_copy(update={"parent_evidence_sha256": "0" * 64}), "missing or changed"
        )
        _refuse_fork(
            h, valid.model_copy(update={"planner_model_id": QWEN_ALIAS}), "configured Qwen"
        )
        plan = cast(dict[str, Any], copy.deepcopy(valid.reviewed_plan))
        plan["requirements"][0]["text"] = "forged"
        _refuse_fork(h, valid.model_copy(update={"reviewed_plan": plan}), "not an authorized edit")
        result = fork_reviewed_child(
            h.composition, valid, evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
        changed = _proposal(
            _envelope("red cup"),
            affirmative_items([{"segment": 0, "kind": "entity", "excerpt": "red cup"}]),
        )
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                h.composition,
                valid.model_copy(update={"reviewed_ledger": changed}),
                evaluated_at=datetime.now(UTC),
                second_reader=Judge(),
            )
        child = h.runtime.store.get_job(result.child_job_id)
        assert child is not None and child.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_parent_etag_race_is_atomic_before_child_creation(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    original = type(h.runtime.store).create_job
    packet = _v2(h, proposal)

    def race(store: Any, *args: Any, **kwargs: Any) -> Any:
        with store._write_transaction() as connection:
            connection.execute(
                "UPDATE correction_jobs SET etag = ? WHERE job_id = ?", ("0" * 64, h.parent_id)
            )
        return original(store, *args, **kwargs)

    monkeypatch.setattr(type(h.runtime.store), "create_job", race)
    try:
        _refuse_fork(h, packet, "import was refused")
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_reference_binding_uses_replacement_ledger(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Labelled test-only judge-reader variant: the reference fixture carries the labelled store
    # reader's stamp; the unchanged profile's refusal is asserted below.
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        language_fields=SIMULATION_FIELDS,
        judge_store_reader=True,
    )
    try:
        reference = h.source
        frozen = _reference_bundle(h, reference)
        path = _write(h, "child-reference.json", frozen.model_dump_json().encode())
        plan = copy.deepcopy(h.plan_payload)
        plan["edits"][0]["reference_ids"] = ["asset-w"]
        packet = _v2(h, proposal).model_copy(
            update={
                "reference_bundle_path": path,
                "explicit_reference_ids": ("asset-w",),
                "reviewed_plan": plan,
            }
        )
        result = fork_reviewed_child(
            h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
        assert result.created
        image_path = _write(h, "reference-image.png", reference)
        _register(
            h,
            _decision(
                h,
                result.child_job_id,
                "reference-ledger",
                reference_images=(ReviewedReferenceImage("asset-w", "reference-w", image_path),),
            ),
        )
        stored = h.composition.registry.resolve(
            "authorization-reference-ledger", actor_id="actor-1"
        )
        assert stored is not None
        assert h.composition.registry.resolve_authority(stored).job_id == result.child_job_id
        wrong = _reference_bundle(h, reference, ledger_id="other-ledger")
        wrong_path = _write(h, "wrong-reference.json", wrong.model_dump_json().encode())
        _refuse_fork(
            h,
            packet.model_copy(
                update={"child_job_id": "wrong-reference", "reference_bundle_path": wrong_path}
            ),
            "another requirement ledger",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_unchanged_simulation_profile_refuses_the_labelled_reader_stamp(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        planner = h.resolved.settings.requirement_planner
        assert planner is not None and planner.language_fields.model_text_reader.mode == "off"
        path = _write(
            h, "child-reference.json", _reference_bundle(h, h.source).model_dump_json().encode()
        )
        plan = copy.deepcopy(h.plan_payload)
        plan["edits"][0]["reference_ids"] = ["asset-w"]
        packet = _v2(h, proposal).model_copy(
            update={
                "reference_bundle_path": path,
                "explicit_reference_ids": ("asset-w",),
                "reviewed_plan": plan,
            }
        )
        with pytest.raises(StoreTransferSetupError) as refused:
            fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )
        assert str(refused.value) == STALE_READER_MESSAGE
        assert h.runtime.store.get_job(packet.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_registry_recomputes_lineage_on_every_resolution(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        result = fork_reviewed_child(
            h.composition, _v2(h, proposal), evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
        _register(h, _decision(h, result.child_job_id, "tamper"))
        record = next(
            r
            for r in h.runtime.store.artifacts_for_job(result.child_job_id)
            if r.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        read = type(h.runtime.store).read_artifact
        payload = read(h.runtime.store, record.artifact_id)
        for target in (
            "child_digest",
            "proposal",
            "parent_digest",
            "parent_absence",
            "source",
            "attempts",
            "downgrade",
            "model_identity",
            "reviewer_identity",
            "route_identity",
            "parentplan_digest",
        ):
            raw = json.loads(payload)
            if target == "child_digest":
                raw["ledger_review"]["child_ledger_sha256"] = "0" * 64
            if target == "proposal":
                raw["ledger_review"]["proposal"]["payload"]["requirements"][0]["kind"] = "entity"
            if target == "parent_digest":
                raw["parent"]["ledger_sha256"] = "0" * 64
            if target == "parent_absence":
                raw["parent"].update(ledger_id=None, ledger_sha256=None)
            if target == "source":
                raw["ledger_review"]["source"] = "reviewer_corrected"
            if target == "attempts":
                raw["ledger_review"]["parent_attempts"][0]["model_id"] = "other"
            if target == "downgrade":
                raw["schema_version"] = "reviewed-plan-lineage-v1"
            if target == "model_identity":
                raw["planner_model_id"] = "different-simulator"
                raw["ledger_review"]["planner_model_id"] = "different-simulator"
            if target == "reviewer_identity":
                raw["reviewer_id"] = "different-reviewer"
                raw["ledger_review"]["reviewer_id"] = "different-reviewer"
            if target == "route_identity":
                raw["child"]["service_id"] = "different-route"
            if target == "parentplan_digest":
                raw["parent"]["plan_sha256"] = "0" * 64
            changed = json.dumps(
                raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
            with monkeypatch.context() as scope:
                # Coherent untrusted artifact metadata must not substitute for
                # recomputation or the saved authorization's author/route binding.
                artifacts = type(h.runtime.store).artifacts_for_job
                scope.setattr(
                    type(h.runtime.store),
                    "artifacts_for_job",
                    lambda store, job_id, changed=changed, artifacts=artifacts: tuple(
                        replace(
                            r, sha256=hashlib.sha256(changed).hexdigest(), size_bytes=len(changed)
                        )
                        if r.artifact_id == record.artifact_id
                        else r
                        for r in artifacts(store, job_id)
                    ),
                )
                scope.setattr(
                    type(h.runtime.store),
                    "read_artifact",
                    lambda store, artifact_id, changed=changed: (
                        changed if artifact_id == record.artifact_id else read(store, artifact_id)
                    ),
                )
                with pytest.raises(ReviewedAuthorizationError):
                    h.composition.registry.resolve("authorization-tamper", actor_id="actor-1")
        # Parent change invalidates both registration and existing execution authority.
        with h.runtime.store._write_transaction() as connection:
            connection.execute(
                "UPDATE correction_jobs SET etag = ? WHERE job_id = ?", ("0" * 64, h.parent_id)
            )
        with pytest.raises(ReviewedAuthorizationError, match="parent binding changed"):
            h.composition.registry.resolve("authorization-tamper", actor_id="actor-1")
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_reviewer_corrected_ledger_is_labelled_as_replay(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        packet = _v2(
            h,
            proposal,
            ledger_source="reviewer_corrected",
            plan_source="reviewer_corrected",
            planner_provider_id="human-review",
            planner_model_id="reviewer-1",
        )
        result = fork_reviewed_child(
            h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
        )
        _register(h, _decision(h, result.child_job_id, "corrected"))
        stored = h.composition.registry.resolve("authorization-corrected", actor_id="actor-1")
        assert stored is not None
        assert (
            stored.support_request.reviewed_plan.provenance.evidence_source
            is PlannerEvidenceSource.REVIEWER_CORRECTED
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_child_paths_are_normalized_and_cannot_alias_parent(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        packet = _v2(h, proposal)
        _refuse_fork(
            h,
            packet.model_copy(
                update={"child_output_dir": h.parent_request.output_dir.replace("/", "\\")}
            ),
            "own job and output directory",
        )
        _refuse_fork(
            h,
            packet.model_copy(update={"child_output_dir": "runs/../escape"}),
            "child request is invalid",
        )
        result = fork_reviewed_child(
            h.composition,
            packet.model_copy(
                update={"child_output_dir": packet.child_output_dir.replace("/", "\\")}
            ),
            evaluated_at=datetime.now(UTC),
            second_reader=Judge(),
        )
        assets = h.runtime.load_request_assets(
            result.child_job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        assert assets.request.output_dir == packet.child_output_dir
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_concurrent_divergent_ledgers_have_one_immutable_winner(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    try:
        original, enhanced = request_prompt_envelopes(h.parent_request)
        other = _proposal(
            original, affirmative_items([{"segment": 0, "kind": "entity", "excerpt": "red cup"}])
        )
        planner = h.resolved.settings.requirement_planner
        assert planner is not None
        other_ledger = construct_reviewed_ledger(
            other,
            original=original,
            enhanced=enhanced,
            settings=planner,
            policy=h.parent_request.policy,
            provider_id=SIMULATION_IDENTITY[0],
        )
        other_plan = copy.deepcopy(h.plan_payload)
        other_plan["requirements"][0].update(id=other_ledger.requirements[0].id, kind="entity")
        other_plan["edits"][0]["requirement_ids"] = [other_ledger.requirements[0].id]
        first = _v2(h, proposal)
        second = first.model_copy(update={"reviewed_ledger": other, "reviewed_plan": other_plan})

        def submit(packet: ReviewedForkPacketFile) -> ReviewedForkResult:
            return fork_reviewed_child(
                h.composition, packet, evaluated_at=datetime.now(UTC), second_reader=Judge()
            )

        results = await asyncio.gather(
            asyncio.to_thread(submit, first),
            asyncio.to_thread(submit, second),
            return_exceptions=True,
        )
        successes = [result for result in results if isinstance(result, ReviewedForkResult)]
        assert len(successes) == 1
        assert any(isinstance(result, OperatorReviewError) for result in results)
        records = h.runtime.store.artifacts_for_job(first.child_job_id)
        bundle_record = next(
            r for r in records if r.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        )
        lineage_record = next(
            r for r in records if r.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        bundle = json.loads(h.runtime.store.read_artifact(bundle_record.artifact_id))
        lineage = decode_lineage(h.runtime.store.read_artifact(lineage_record.artifact_id))
        assert bundle["ledger_sha256"] in {h.ledger.sha256, other_ledger.sha256}
        assert lineage.admitted_ledger_sha256 == bundle["ledger_sha256"]
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_parent_evidence_append_race_refuses_before_creation(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=SIMULATION_FIELDS
    )
    create = type(h.runtime.store).create_job

    def append_before_creation(store: Any, *args: Any, **kwargs: Any) -> Any:
        store.add_artifact(
            h.parent_id, CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", b"{}"
        )
        return create(store, *args, **kwargs)

    monkeypatch.setattr(type(h.runtime.store), "create_job", append_before_creation)
    try:
        _refuse_fork(h, _v2(h, proposal), "import was refused")
    finally:
        await h.runtime.close()
