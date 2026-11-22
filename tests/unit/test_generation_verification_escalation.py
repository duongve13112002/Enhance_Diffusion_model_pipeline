"""Decisions 236, 245 and 248: Claude Haiku 5.5 verification escalation of generation.

CPU only. The local VLM is a scripted ``ScriptedTransport`` double behind the real
``VisualVerifier``; the Claude client is the labelled ``ScriptedClaude`` double of the
decision 236 tests. No network, credential, GPU or provider call happens, and nothing here
is live evidence. Every test name maps to a row of the pre-mortem coverage table in
``tasks/R3_GEN_VERIFY_ESC_TASK.md``.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import shutil
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementStatus
from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.claude_escalation import escalation_controller_from_settings
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.claude_visual_transport import local_verification_failed
from image_correction.config import (
    GenerationAcceptanceSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    ImageSize,
)
from image_correction.generation_acceptance import (
    CandidateVerdict,
    GenerationAcceptanceError,
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationReferenceItem,
    _escalate,
    _judge,
    _LocalResult,
    _verify_locally,
    build_generation_verification_request,
    candidate_request_id,
    references_sha256,
)
from image_correction.generation_acceptance import (
    accept_generation_candidates as _accept_generation_candidates,
)
from image_correction.generation_acceptance import (
    judge_candidate as _judge_candidate,
)
from image_correction.generation_pipeline import verdict_summary
from image_correction.generation_verification_escalation import (
    ClaudeGenerationEscalation,
    generation_escalation_from_settings,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.result_gate import FinalResultStatus
from image_correction.verification_contracts import (
    VerificationCheckRef,
    VerificationRecommendation,
)
from image_correction.verification_merge import merge_verification_payloads
from image_correction.visual_composition import VisualEvidenceStore
from image_correction.visual_verifier import (
    GenerationVerificationEscalation,
    GenerationVerificationProvenance,
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.config_factories import generation_acceptance_payload
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    message,
    paths,
)
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    MISSING,
    UNCLEAR,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    image_payload,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.test_claude_escalation import (
    controller_for,
    escalation_settings,
    outcomes,
    overlaid,
    record_window,
    reserve,
    settle,
)

PROMPT, LEDGER = tags_ledger()


def judge_candidate(**kwargs: Any) -> CandidateVerdict:
    """The profile these tests stand for lists the local verifier and Claude (decision 537)."""

    kwargs.setdefault("count_gate", LISTED_GATE)
    return _judge_candidate(**kwargs)


async def accept_generation_candidates(**kwargs: Any) -> GenerationAcceptanceResult:
    kwargs.setdefault("count_gate", LISTED_GATE)
    return await _accept_generation_candidates(**kwargs)


REVIEW_DIR = "./runs/claude-provider/escalation-disagreements"
CLAUDE_MODEL = "claude-haiku-5-5"
SATISFIED = "yes - clearly shown"
NEGATIVE_SATISFIED = "yes - forbidden item absent"
NEGATIVE_VIOLATED = "no - forbidden item present"
# A candidate whose requirements stay unverified is routed to review, never to a pass.
UNVERIFIED = FinalResultStatus.NEEDS_REVIEW


# --- doubles and builders ------------------------------------------------------------------


def claude_settings() -> VisualVerifierSettings:
    return VisualVerifierSettings(
        independence_scope="trust_all",
        verifier_provider_id="claude",
        verifier_model_id=CLAUDE_MODEL,
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        protocol="observation_first_v1",
        timeout_seconds=60.0,
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
    )


def claude_reply(
    request: GenerationVerificationRequest,
    answers: Mapping[str, str] | None = None,
    *,
    counts: Mapping[str, Mapping[str, Any]] | None = None,
    damage: str = "no other damage",
) -> Any:
    """The Claude Messages reply of an honest verifier for exactly ``request``."""

    keys = {f"r{index}" for index in range(len(request.requirements))}
    count_keys = {
        f"r{index}" for index, item in enumerate(request.requirements) if item.kind.value == "count"
    }
    if set(answers or {}) - keys or set(counts or {}) - count_keys:
        raise ValueError("scripted reply keys must name declared wire requirements")
    reply: dict[str, Any] = {}
    for index, item in enumerate(request.requirements):
        key = f"r{index}"
        default = NEGATIVE_SATISFIED if item.kind.value == "negative" else SATISFIED
        reply[key] = {
            "requirement": item.text,
            "evidence": f"The image shows {key}.",
            "answer": (answers or {}).get(key, default),
        }
        if item.kind.value == "count":
            if counts is None or key not in counts:
                raise ValueError("COUNT reply requires an explicit model count response")
            reply[key].update(counts[key])
    reply["other"] = {"evidence": "Nothing else is visibly wrong.", "answer": damage}
    return message(json.dumps(reply, ensure_ascii=False))


def request_for(
    candidate: GenerationCandidate,
    *,
    ledger: Any = LEDGER,
    prompt: str = PROMPT,
    references: Sequence[GenerationReferenceItem] = (),
    allow_cloud: bool = True,
    job_id: str = JOB_ID,
) -> GenerationVerificationRequest:
    return build_generation_verification_request(
        job_id=job_id,
        candidate=candidate,
        ledger=ledger,
        original_prompt=prompt,
        references=references,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        allow_cloud=allow_cloud,
    )


def escalation_for(
    root: Path, *steps: Any, **flags: Any
) -> tuple[ClaudeGenerationEscalation, Any, FakeClient]:
    prompts = root / "prompts" / "vlm"
    if not prompts.exists():
        shutil.copytree(ROOT / "prompts" / "vlm", prompts)
    configured = escalation_settings(roles=("verification",), **flags)
    controller, store, factory = controller_for(root, *steps, configured=configured)
    escalation = ClaudeGenerationEscalation(
        controller,
        project_root=root,
        settings=claude_settings(),
        evidence_store=VisualEvidenceStore(),
        disagreement_directory=REVIEW_DIR,
    )
    return escalation, store, factory.client


def acceptance_settings(**overrides: object) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**overrides))


def accept(
    candidates: Sequence[GenerationCandidate],
    transport: ScriptedTransport,
    escalation: Any,
    *,
    job_id: str = JOB_ID,
    ledger: Any = LEDGER,
    prompt: str = PROMPT,
    references: Sequence[GenerationReferenceItem] = (),
    allow_cloud: bool = True,
    judge: ScriptedJudge | None = None,
    cap_reasons: Sequence[str] = (),
) -> GenerationAcceptanceResult:
    return asyncio.run(
        accept_generation_candidates(
            job_id=job_id,
            ledger=ledger,
            original_prompt=prompt,
            candidates=candidates,
            references=references,
            cap_reasons=cap_reasons,
            settings=acceptance_settings(),
            verifier=real_verifier(transport),
            judge=judge,
            dino_client=None,
            planner_provider_id="qwen",
            planner_model_id="qwen-planner",
            max_identity_references_per_call=4,
            max_identity_extra_calls=0,
            allow_cloud=allow_cloud,
            escalation=escalation,
        )
    )


def per_candidate(
    answers: Mapping[int, Mapping[str, str]],
) -> Callable[[VisualVerifierCall], str]:
    """Scripted local answers keyed by candidate index (``candidate_request_id`` order)."""

    from tests.unit.generation_acceptance_doubles import observation_reply

    def reply(call: VisualVerifierCall) -> str:
        for index, scripted in answers.items():
            if call.request_id == candidate_request_id(JOB_ID, index):
                return observation_reply(call, scripted)
        return observation_reply(call)

    return reply


def routed_jobs(store: Any) -> list[str]:
    """Jobs the failure-rate window routed to Claude (trigger b)."""

    with closing(sqlite3.connect(store._path)) as connection:
        return [row[0] for row in connection.execute("SELECT job_id FROM claude_escalation_routes")]


def by_index(result: GenerationAcceptanceResult) -> dict[int, CandidateVerdict]:
    return {item.candidate_index: item for item in result.ranked}


def review_records(root: Path) -> list[dict[str, Any]]:
    directory = root / REVIEW_DIR
    if not directory.exists():
        return []
    return [json.loads(item.read_text("utf-8")) for item in sorted(directory.glob("*.json"))]


# --- 248.1: every candidate local first, Claude only for the top-ranked one that needs it --


def test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one(
    tmp_path: Path,
) -> None:
    candidates = [
        generation_candidate(i, color) for i, color in enumerate(("red", "green", "blue"))
    ]
    transport = ScriptedTransport(
        per_call=per_candidate({0: {"r0": UNCLEAR}, 1: {"r0": UNCLEAR}, 2: {"r0": MISSING}})
    )
    escalation, store, claude = escalation_for(
        tmp_path, claude_reply(request_for(candidates[0]), {"r0": SATISFIED})
    )
    result = accept(candidates, transport, escalation)
    verdicts = by_index(result)
    assert len(transport.calls) == 3  # Every candidate is verified locally first.
    assert len(claude.calls) == 1  # One escalation per job, 248.1.
    assert result.automatic_passes == (0,) and result.ranked[0].candidate_index == 0
    escalated = verdicts[0].verification
    assert escalated is not None and escalated.provenance.escalation is not None
    label = escalated.provenance.escalation
    assert (label.trigger, label.local_outcome) == ("per_request", "unverifiable")
    assert label.local_evidence_request_id == candidate_request_id(JOB_ID, 0)
    assert escalated.provenance.verifier_provider_id == "claude"
    assert escalated.provenance.verifier_model_id == CLAUDE_MODEL
    # The unescalated candidates keep their local evidence and are never passes.
    for index in (1, 2):
        verification = verdicts[index].verification
        assert verification is not None and verification.provenance.escalation is None
        assert verification.provenance.verifier_provider_id == "local"
    assert verdicts[1].status is UNVERIFIED
    assert verdicts[2].status is FinalResultStatus.NOT_COMPLETED
    assert store.escalation_counts(JOB_ID)["successful_24h"] == 1
    # One outcome per job, failed when any candidate failed (any, never all).
    assert outcomes(store) == [(JOB_ID, "verification", 1)]


def test_a_job_with_only_usable_local_verdicts_never_escalates(tmp_path: Path) -> None:
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    escalation, store, claude = escalation_for(tmp_path)
    result = accept(candidates, ScriptedTransport(), escalation)
    assert result.automatic_passes == (0, 1) and not claude.calls
    # One local outcome per job, however many candidates it holds.
    assert outcomes(store) == [(JOB_ID, "verification", 0)]


@pytest.mark.parametrize("passing_index", [0, 1])
@pytest.mark.parametrize("window", [False, True])
def test_a_local_pass_means_no_candidate_needs_claude(
    tmp_path: Path, passing_index: int, window: bool
) -> None:
    # F1: a locally passed candidate decides the selection; the other candidate's failure
    # buys no call, no window routing and no failed outcome (248.1).
    failing_index = 1 - passing_index
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    transport = ScriptedTransport(per_call=per_candidate({failing_index: {"r0": UNCLEAR}}))
    escalation, store, claude = escalation_for(tmp_path, per_request=not window)
    if window:
        record_window(store, failed=5)  # The window would route this job to Claude.
    before = store.escalation_counts(JOB_ID)
    result = accept(candidates, transport, escalation)
    assert not claude.calls and len(transport.calls) == 2
    assert result.automatic_passes == (passing_index,)
    assert result.ranked[0].candidate_index == passing_index and result.ranked[0].passed
    failing = by_index(result)[failing_index]
    assert failing.status is UNVERIFIED and failing.verification is not None
    assert failing.verification.provenance.escalation is None
    assert store.escalation_counts(JOB_ID) == before  # No reservation, nothing held.
    assert routed_jobs(store) == []
    assert [row for row in outcomes(store) if row[0] == JOB_ID] == [(JOB_ID, "verification", 0)]


def _identity_case(case: str) -> dict[str, Any]:
    refs = (reference_item("k1", "#112233", [LEDGER.requirements[0].id]),)
    return {
        "cap": {"cap_reasons": ("budget_reached",)},
        "no_judge": {"references": refs},
        "unconfirmed": {
            "references": refs,
            "judge": ScriptedJudge({"k1": ("unknown", "consistent")}),
        },
    }[case]


@pytest.mark.parametrize("window", [False, True])
@pytest.mark.parametrize("case", ["cap", "no_judge", "unconfirmed"])
def test_a_candidate_no_fill_can_lift_is_not_escalated(
    tmp_path: Path, case: str, window: bool
) -> None:
    # F1 sibling: a job cap or a settled identity shortfall keeps the candidate unpassed
    # whatever Claude says, so the call is not made and the job is not window-routed.
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path, per_request=not window)
    if window:
        record_window(store, failed=5)
    before = store.escalation_counts(JOB_ID)
    result = accept(
        [candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation, **_identity_case(case)
    )
    assert not claude.calls and not result.automatic_passes
    assert result.ranked[0].status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert store.escalation_counts(JOB_ID) == before and routed_jobs(store) == []
    assert [row for row in outcomes(store) if row[0] == JOB_ID] == [(JOB_ID, "verification", 1)]


def test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed(
    tmp_path: Path,
) -> None:
    # F2: the outcome is "failed" when any candidate failed locally (any, never all), also
    # when the cap leaves no candidate that a call could lift.
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    transport = ScriptedTransport(per_call=per_candidate({0: {"r0": UNCLEAR}, 1: {"r0": MISSING}}))
    escalation, store, claude = escalation_for(tmp_path)
    accept(candidates, transport, escalation, cap_reasons=("budget_reached",))
    assert not claude.calls and routed_jobs(store) == []
    assert outcomes(store) == [(JOB_ID, "verification", 1)]


def test_a_local_error_escalates_and_the_report_is_claudes_alone(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    escalation, _, claude = escalation_for(tmp_path, claude_reply(request_for(candidate)))
    result = accept([candidate], ScriptedTransport(raw="not json"), escalation)
    verdict = result.ranked[0]
    assert verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS and len(claude.calls) == 1
    assert verdict.verification is not None
    label = verdict.verification.provenance.escalation
    assert label is not None and label.local_outcome == "error"
    assert label.local_error_code == "visual_verifier_output_invalid"
    assert label.local_provenance is None and label.claude_filled == ()


def test_a_preflight_refusal_is_never_a_local_failure() -> None:
    refusal = VisualVerifierError("claude_cloud_not_allowed", "x")
    unavailable = VisualVerifierError("visual_verifier_unavailable", "x")
    assert local_verification_failed(None, refusal) is None  # Never escalated.
    assert local_verification_failed(None, unavailable) is True


def test_a_local_transport_failure_escalates_and_is_labelled_as_an_error(
    tmp_path: Path,
) -> None:
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path, claude_reply(request_for(candidate)))
    result = accept([candidate], ScriptedTransport(error=ValueError("boom")), escalation)
    verdict = result.ranked[0]
    assert verdict.verification is not None and verdict.verification.provenance.escalation
    assert verdict.verification.provenance.escalation.local_outcome == "error"
    assert len(claude.calls) == 1 and outcomes(store) == [(JOB_ID, "verification", 1)]


def test_without_cloud_permission_nothing_is_escalated(tmp_path: Path) -> None:
    escalation, store, claude = escalation_for(tmp_path)
    result = accept(
        [generation_candidate(0, "red")],
        ScriptedTransport(answers={"r0": UNCLEAR}),
        escalation,
        allow_cloud=False,
    )
    assert result.ranked[0].status is UNVERIFIED
    assert not claude.calls and outcomes(store) == []  # 7.1


# --- 248.3 and 2.1-2.3: the stricter verdict wins, Claude never upgrades a local failure ---


@pytest.mark.parametrize(
    ("local_r1", "claude_r1", "merged", "conflict"),
    [
        (SATISFIED, MISSING, "violated", True),  # Claude finds a defect the local VLM missed.
        (SATISFIED, SATISFIED, "satisfied", False),
        (UNCLEAR, MISSING, "violated", False),  # A fill, not a disagreement.
        (UNCLEAR, SATISFIED, "satisfied", False),
    ],
)
def test_the_stricter_verdict_wins_and_a_disagreement_is_recorded(
    tmp_path: Path, local_r1: str, claude_r1: str, merged: str, conflict: bool
) -> None:
    candidate = generation_candidate(0, "red")
    escalation, _, claude = escalation_for(
        tmp_path, claude_reply(request_for(candidate), {"r0": SATISFIED, "r1": claude_r1})
    )
    transport = ScriptedTransport(answers={"r0": UNCLEAR, "r1": local_r1})
    verdict = accept([candidate], transport, escalation).ranked[0]
    assert verdict.verification is not None
    checks = verdict.verification.payload.checks
    statuses = {check.requirement_id: check.status.value for check in checks}
    assert statuses[LEDGER.requirements[1].id] == merged
    assert statuses[LEDGER.requirements[0].id] == "satisfied"  # Claude filled the gap only.
    label = verdict.verification.provenance.escalation
    assert label is not None and bool(label.disagreements) is conflict
    assert (verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS) is (merged == "satisfied")
    assert len(review_records(tmp_path)) == (1 if conflict else 0)
    assert len(claude.calls) == 1


def test_a_locally_violated_candidate_is_never_escalated_so_claude_cannot_upgrade_it(
    tmp_path: Path,
) -> None:
    escalation, _, claude = escalation_for(tmp_path)
    transport = ScriptedTransport(answers={"r0": UNCLEAR, "r1": MISSING})
    verdict = accept([generation_candidate(0, "red")], transport, escalation).ranked[0]
    assert verdict.status is FinalResultStatus.NOT_COMPLETED  # 2.2
    assert not claude.calls


def test_the_merge_keeps_a_local_violation_whatever_claude_says(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    request = request_for(candidate, allow_cloud=False)
    transport = ScriptedTransport(answers={"r0": UNCLEAR, "r1": MISSING})
    local = asyncio.run(real_verifier(transport).verify_generation_live(request))
    escalation, _, _ = escalation_for(
        tmp_path, claude_reply(request, {"r0": SATISFIED, "r1": SATISFIED})
    )
    merged = asyncio.run(
        escalation.verify(
            request,
            job_id=JOB_ID,
            candidate_index=0,
            trigger="per_request",
            local_report=local,
            local_error=None,
        )
    )
    statuses = {check.requirement_id: check.status.value for check in merged.payload.checks}
    assert statuses[LEDGER.requirements[1].id] == "violated"  # 248.3, 2.2
    assert merged.payload.recommendation.value != "accept"
    assert merged.provenance.escalation is not None
    assert len(merged.provenance.escalation.disagreements) == 1


def test_resolve_review_is_opt_in_and_never_lifts_a_rejection() -> None:
    request = request_for(generation_candidate(0, "red"), allow_cloud=False)

    def payload(answers: Mapping[str, str]) -> Any:
        transport = ScriptedTransport(answers=answers)
        return asyncio.run(real_verifier(transport).verify_generation_live(request)).payload

    context = request.validation_context()
    local, filling = payload({"r0": UNCLEAR}), payload({})
    assert local.recommendation.value == "review"
    kept = merge_verification_payloads(local, filling, context=context)
    assert kept.payload.recommendation.value == "review"  # Correction keeps the stricter one.
    lifted = merge_verification_payloads(local, filling, context=context, resolve_review=True)
    assert lifted.payload.recommendation.value == "accept"
    violated = payload({"r0": MISSING})
    for pair in ((violated, filling), (filling, violated), (local, violated)):
        merged = merge_verification_payloads(*pair, context=context, resolve_review=True)
        assert merged.payload.recommendation.value != "accept"
    damaged = asyncio.run(
        real_verifier(
            ScriptedTransport(answers={"r0": UNCLEAR}, damage="yes - something else was damaged")
        ).verify_generation_live(request)
    ).payload
    merged = merge_verification_payloads(damaged, filling, context=context, resolve_review=True)
    assert merged.payload.recommendation.value == "review"  # An unresolved issue stays.


@cache
def _answer_pool() -> tuple[tuple[Any, ...], Any]:
    """Real observation payloads for every answer combination of the requirements."""

    from tests.unit.generation_acceptance_doubles import observation_reply

    request = request_for(generation_candidate(0, "red"), allow_cloud=False)
    pool = []
    for picks in itertools.product(range(3), repeat=len(request.requirements)):
        for damage in ("no other damage", "yes - something else was damaged"):

            def reply(
                call: VisualVerifierCall, picks: tuple[int, ...] = picks, damage: str = damage
            ) -> str:
                # Per item: satisfied, violated or unverifiable, from its own answer options.
                options = {
                    key: item["properties"]["answer"]["enum"]
                    for key, item in call.response_schema["properties"].items()
                    if key != "other"
                }
                chosen = {
                    key: (values[0], values[-2], values[-1])[pick]
                    for (key, values), pick in zip(options.items(), picks, strict=True)
                }
                return observation_reply(call, chosen, damage=damage)

            report = asyncio.run(
                real_verifier(ScriptedTransport(per_call=reply)).verify_generation_live(request)
            )
            pool.append(report.payload)
            if report.payload.recommendation.value == "accept":
                # A clean REVIEW, with and without a free-text uncertainty that keeps it open,
                # and a clean REJECT, which no clean check may lift.
                reject = {"recommendation": VerificationRecommendation.REJECT}
                pool.append(report.payload.model_copy(update=reject))
                review = {"recommendation": VerificationRecommendation.REVIEW}
                pool.append(report.payload.model_copy(update=review))
                unclear = {**review, "uncertainties": ("the scene is unclear",)}
                pool.append(report.payload.model_copy(update=unclear))
    return tuple(pool), request.validation_context()


@settings(max_examples=150, deadline=None, derandomize=True)
@given(data=st.data(), resolve=st.booleans())
def test_property_resolve_review_never_lifts_a_rejection_or_an_open_item(
    data: st.DataObject, resolve: bool
) -> None:
    # F3 (decision 130): the merge rule as an invariant over real payload pairs.
    pool, context = _answer_pool()
    # The clean payloads are few; drawing them on their own keeps the lift cases in reach.
    clean = tuple(
        item
        for item in pool
        if not item.new_issues
        and all(check.status is RequirementStatus.SATISFIED for check in item.checks)
    )
    source = st.one_of(st.sampled_from(pool), st.sampled_from(clean))
    local = data.draw(source)
    claude = data.draw(source)
    merged = merge_verification_payloads(local, claude, context=context, resolve_review=resolve)
    payload = merged.payload
    rank = {"accept": 0, "review": 1, "reject": 2}
    stricter = max((local.recommendation.value, claude.recommendation.value), key=rank.__getitem__)
    chosen = payload.recommendation.value
    if not resolve:
        assert chosen == stricter  # Correction keeps the stricter one.
    if "reject" in (local.recommendation.value, claude.recommendation.value):
        assert chosen == "reject"  # REJECT is never lifted.
    if chosen == "accept":
        assert all(item.status is RequirementStatus.SATISFIED for item in payload.checks)
        assert not payload.new_issues and not payload.uncertainties
        assert not payload.preservation_checks
    if rank[chosen] < rank[stricter]:
        # Only a REVIEW is ever lifted, and only to a fully clean ACCEPT.
        assert resolve and stricter == "review" and chosen == "accept"


def test_the_generation_disagreement_record_binds_candidate_ledger_and_references(
    tmp_path: Path,
) -> None:
    reference = reference_item("k1", "#112233", [LEDGER.requirements[0].id])
    candidate = generation_candidate(2, "blue")
    escalation, _, _ = escalation_for(
        tmp_path,
        claude_reply(
            request_for(candidate, references=(reference,)), {"r0": SATISFIED, "r1": MISSING}
        ),
    )
    transport = ScriptedTransport(answers={"r0": UNCLEAR, "r1": SATISFIED})
    result = accept(
        [candidate],
        transport,
        escalation,
        references=(reference,),
        judge=ScriptedJudge({"k1": ("match", "consistent")}),
    )
    verdict = result.ranked[0]
    (record,) = review_records(tmp_path)
    assert record["schema_version"] == "claude-generation-verification-disagreement-v1"
    assert "source_sha256" not in record  # 5.1: a generation job has no source image.
    assert record["candidate_index"] == 2 and record["job_id"] == JOB_ID
    assert record["candidate_sha256"] == verdict.candidate_sha256
    assert record["ledger_sha256"] == verdict.ledger_sha256 == LEDGER.sha256
    assert (
        record["references_sha256"] == verdict.references_sha256 == references_sha256((reference,))
    )
    assert record["merged_status"] == "violated"
    assert record["local"]["status"] != record["claude"]["status"]
    assert record["check"]["kind"] == "requirement"
    assert verdict.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS


def test_claude_never_adds_a_requirement_it_was_not_asked_about(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    request = request_for(candidate)
    reply = json.loads(claude_reply(request).content[0].text)
    reply["r9"] = {"requirement": "invented", "evidence": "x", "answer": SATISFIED}
    escalation, _, _ = escalation_for(tmp_path, message(json.dumps(reply)))
    result = accept([candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation)
    verdict = result.ranked[0]
    assert verdict.status is UNVERIFIED  # 2.3
    assert any(reason.startswith("claude_escalation_failed_") for reason in verdict.reason_codes)


# --- 248.4: no cloud release for automatic references -------------------------------------


def automatic_reference() -> GenerationReferenceItem:
    base = image_payload("ref-auto", ImageRole.REFERENCE, "#445566")
    carrier = AutomaticReferenceImage(
        descriptor=base.descriptor,
        blob=AutoReferenceBlob(
            job_id=JOB_ID,
            bundle_id="bundle-1",
            artifact_id="artifact-1",
            sha256=base.descriptor.sha256,
            media_type="image/png",
            width=base.descriptor.size.width,
            height=base.descriptor.size.height,
            byte_count=base.descriptor.byte_count,
            authorization_id="auth-1",
            route="local",
        ),
    )
    return GenerationReferenceItem(
        keyword_id="auto-1",
        description="a horse",
        image=carrier,
        requirement_ids=(LEDGER.requirements[0].id,),
    )


def test_automatic_references_block_the_escalation_and_the_candidate_stays_unverified(
    tmp_path: Path,
) -> None:
    # The local verifier of an automatic reference needs a live release dispatch, so the
    # local pass runs without it and the driver step is exercised on its own.
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path)
    local = _LocalResult(candidate)
    local.request = request_for(candidate)
    asyncio.run(
        _verify_locally(
            local,
            verifier=real_verifier(ScriptedTransport(answers={"r0": UNCLEAR})),
            deadline_monotonic=None,
        )
    )
    verdict = _judge(local, job_id=JOB_ID, ledger=LEDGER, refs=(), cap_reasons=())
    escalated = asyncio.run(
        _escalate(
            escalation,
            {0: local},
            [verdict],
            job_id=JOB_ID,
            refs=(automatic_reference(),),
            mode="off",
            deadline_monotonic=None,
        )
    )
    assert escalated is None and local.escalation_failure == "blocked_automatic_reference"
    blocked = _judge(local, job_id=JOB_ID, ledger=LEDGER, refs=(), cap_reasons=())
    assert blocked.status is UNVERIFIED  # 248.4: unverified, never a pass.
    assert "claude_escalation_blocked_automatic_reference" in blocked.reason_codes
    assert not claude.calls and store.escalation_counts(JOB_ID)["successful_24h"] == 0
    # No call can follow, so the job is not window-routed and its local failure counts.
    assert routed_jobs(store) == [] and outcomes(store) == [(JOB_ID, "verification", 1)]


def test_the_claude_verifier_itself_refuses_an_automatic_reference() -> None:
    candidate = generation_candidate(0, "red")
    request = request_for(candidate, references=(automatic_reference(),))
    verifier = VisualVerifier(".", claude_settings(), ScriptedTransport())
    with pytest.raises(VisualVerifierError) as refused:
        verifier.build_generation_call(request)
    assert refused.value.code == "claude_automatic_reference_not_qualified"


def test_claude_refuses_noncanonical_spatial_exif_before_any_dispatch() -> None:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    image = Image.new("RGB", (8, 6), "red")
    exif = Image.Exif()
    exif[274] = 6  # Orientation: a rotated rendering is not canonical spatial evidence.
    image.save(buffer, format="JPEG", exif=exif)
    data = buffer.getvalue()
    rotated_image = ImagePayload(
        descriptor=ImageDescriptor(
            image_id="cand-0",
            role=ImageRole.CANDIDATE,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.JPEG,
            size=ImageSize(width=8, height=6),
            byte_count=len(data),
        ),
        data=data,
    )
    rotated = GenerationCandidate(
        index=0, seed=0, image=rotated_image, expected_sha256=rotated_image.descriptor.sha256
    )
    verifier = VisualVerifier(".", claude_settings(), ScriptedTransport())
    with pytest.raises(VisualVerifierError) as refused:
        verifier.build_generation_call(request_for(rotated))
    assert refused.value.code in {
        "claude_spatial_exif_not_canonical",
        "claude_spatial_image_invalid",
    }


# --- 248.5 and 245: one shared cap and day share, atomic under concurrency ----------------


def test_the_three_call_job_cap_is_shared_with_the_other_roles(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path)
    for role in ("planner", "prompt_enhancement", "verification"):
        settle(store, reserve(store, f"spent-{role}", JOB_ID, role), "succeeded")
    result = accept([candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation)
    verdict = result.ranked[0]
    assert verdict.status is UNVERIFIED  # 3.1: never a pass.
    assert any(reason.startswith("claude_escalation_failed_") for reason in verdict.reason_codes)
    assert not claude.calls


def test_the_day_share_is_shared_with_correction_jobs(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path, max_calls_per_job=1, max_calls_per_day=2)
    for number in range(2):
        settle(
            store,
            reserve(store, f"correction-{number}", f"other-{number}", "verification"),
            "succeeded",
        )
    result = accept([candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation)
    assert result.ranked[0].status is UNVERIFIED  # 3.2
    assert not claude.calls


def test_concurrent_jobs_reserve_the_last_day_slot_exactly_once(tmp_path: Path) -> None:
    escalation, _, claude = escalation_for(
        tmp_path,
        claude_reply(request_for(generation_candidate(0, "red"), job_id="job-a")),
        max_calls_per_job=1,
        max_calls_per_day=1,
    )

    async def run() -> list[GenerationAcceptanceResult]:
        transport = ScriptedTransport(answers={"r0": UNCLEAR})
        jobs = []
        for job in ("job-a", "job-b"):
            jobs.append(
                accept_generation_candidates(
                    job_id=job,
                    ledger=LEDGER,
                    original_prompt=PROMPT,
                    candidates=[generation_candidate(0, "red")],
                    references=(),
                    cap_reasons=(),
                    settings=acceptance_settings(),
                    verifier=real_verifier(transport),
                    judge=None,
                    dino_client=None,
                    planner_provider_id="qwen",
                    planner_model_id="qwen-planner",
                    max_identity_references_per_call=4,
                    max_identity_extra_calls=0,
                    allow_cloud=True,
                    escalation=escalation,
                )
            )
        return list(await asyncio.gather(*jobs))

    results = asyncio.run(run())
    statuses = sorted(item.ranked[0].status.value for item in results)
    assert statuses == ["needs_review", "passed_automated_checks"]  # 4.1
    assert len(claude.calls) == 1


# --- triggers: per request after the local failure, or the failure-rate window ------------


def test_a_window_routed_job_escalates_with_the_window_trigger_and_adds_no_local_outcome(
    tmp_path: Path,
) -> None:
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(
        tmp_path, claude_reply(request_for(candidate)), per_request=False
    )
    record_window(store, failed=5)
    result = accept([candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation)
    verdict = result.ranked[0]
    assert (
        verdict.verification is not None and verdict.verification.provenance.escalation is not None
    )
    assert verdict.verification.provenance.escalation.trigger == "failure_rate_window"
    assert all(row[0] != JOB_ID for row in outcomes(store))  # A window job is not recounted.
    assert len(claude.calls) == 1


def test_without_a_trigger_for_this_job_the_local_result_stays(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    escalation, store, claude = escalation_for(tmp_path, per_request=False)
    result = accept([candidate], ScriptedTransport(answers={"r0": UNCLEAR}), escalation)
    assert result.ranked[0].status is UNVERIFIED
    assert not claude.calls
    assert outcomes(store) == [(JOB_ID, "verification", 1)]  # The failure feeds the window.


# --- failure paths: a failed escalation never becomes a pass ------------------------------


@pytest.mark.parametrize(
    "bad_reply",
    [
        message("{truncated", stop="max_tokens"),  # 6.3
        message("", stop="refusal"),  # 6.2
        message("not json at all"),
        message(json.dumps({"r0": 1})),
    ],
)
def test_a_failed_claude_verification_keeps_the_local_result(
    tmp_path: Path, bad_reply: Any
) -> None:
    candidates = [generation_candidate(0, "red"), generation_candidate(1, "green")]
    escalation, _, claude = escalation_for(tmp_path, bad_reply)
    transport = ScriptedTransport(per_call=per_candidate({0: {"r0": UNCLEAR}, 1: {"r0": UNCLEAR}}))
    result = accept(candidates, transport, escalation)
    verdicts = by_index(result)
    assert result.automatic_passes == ()
    assert any(code.startswith("claude_escalation_failed_") for code in verdicts[0].reason_codes)
    assert not any(code.startswith("claude_") for code in verdicts[1].reason_codes)
    first = verdicts[0].verification
    assert first is not None and first.provenance.escalation is None  # Local evidence only.
    assert first.provenance.verifier_provider_id == "local"
    assert len(claude.calls) == 1  # No retry, no second candidate: one call per job.


def test_an_unwritable_disagreement_record_discards_the_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = generation_candidate(0, "red")
    escalation, _, claude = escalation_for(
        tmp_path, claude_reply(request_for(candidate), {"r0": SATISFIED, "r1": MISSING})
    )

    def refuse(*_: object, **__: object) -> tuple[Path, ...]:
        raise OSError("disk full")

    monkeypatch.setattr(
        "image_correction.generation_verification_escalation.write_generation_disagreement_records",
        refuse,
    )
    transport = ScriptedTransport(answers={"r0": UNCLEAR, "r1": SATISFIED})
    verdict = accept([candidate], transport, escalation).ranked[0]
    assert verdict.status is UNVERIFIED  # 5.3
    assert "claude_escalation_failed_visual_escalation_merge_refused" in verdict.reason_codes
    assert verdict.verification is not None and verdict.verification.provenance.escalation is None
    assert len(claude.calls) == 1


def test_the_escalator_needs_exactly_one_local_result(tmp_path: Path) -> None:
    candidate = generation_candidate(0, "red")
    escalation, _, _ = escalation_for(tmp_path)
    request = request_for(candidate)
    with pytest.raises(ValueError, match="report or an error"):
        asyncio.run(
            escalation.verify(
                request,
                job_id=JOB_ID,
                candidate_index=0,
                trigger="per_request",
                local_report=None,
                local_error=None,
            )
        )


# --- identity, binding and trust (1.1-1.4, 8.1-8.2) ---------------------------------------


def escalated_verdict(tmp_path: Path, **kwargs: Any) -> CandidateVerdict:
    candidate = kwargs.pop("candidate", generation_candidate(0, "red"))
    ledger = kwargs.pop("ledger", LEDGER)
    prompt = kwargs.pop("prompt", PROMPT)
    escalation, _, _ = escalation_for(
        tmp_path, claude_reply(request_for(candidate, ledger=ledger, prompt=prompt))
    )
    transport = ScriptedTransport(answers={"r0": UNCLEAR})
    return accept([candidate], transport, escalation, ledger=ledger, prompt=prompt).ranked[0]


def test_an_escalated_report_is_bound_to_its_own_candidate_and_ledger(tmp_path: Path) -> None:
    verdict = escalated_verdict(tmp_path)
    report = verdict.verification
    assert report is not None and report.provenance.escalation is not None
    other = generation_candidate(1, "green")
    with pytest.raises(GenerationAcceptanceError):  # 1.1: a foreign candidate's report.
        judge_candidate(
            job_id=JOB_ID,
            candidate=other,
            ledger=LEDGER,
            report=report,
            verification_failure=None,
            references=(),
        )
    with pytest.raises(GenerationAcceptanceError):  # 1.3: references that were not judged.
        judge_candidate(
            job_id=JOB_ID,
            candidate=generation_candidate(0, "red"),
            ledger=LEDGER,
            report=report,
            verification_failure=None,
            references=(reference_item("k1", "#112233", [LEDGER.requirements[0].id]),),
        )
    again = judge_candidate(
        job_id=JOB_ID,
        candidate=generation_candidate(0, "red"),
        ledger=LEDGER,
        report=report,
        verification_failure=None,
        references=(),
    )
    assert again.status is verdict.status


def test_unlabelled_claude_evidence_is_refused_by_the_verdict(tmp_path: Path) -> None:
    verdict = escalated_verdict(tmp_path)
    assert verdict.verification is not None
    provenance = verdict.verification.provenance
    payload = provenance.model_dump(mode="python") | {"escalation": None}
    # The label is part of the Claude contract: without it the provenance itself is invalid.
    with pytest.raises((ValidationError, ValueError, GenerationAcceptanceError)):
        stripped = GenerationVerificationProvenance.model_validate(payload)
        judge_candidate(
            job_id=JOB_ID,
            candidate=generation_candidate(0, "red"),
            ledger=LEDGER,
            report=GenerationVerificationReport(
                payload=verdict.verification.payload, provenance=stripped
            ),
            verification_failure=None,
            references=(),
        )


def test_the_label_cannot_ride_on_a_local_qwen_report(tmp_path: Path) -> None:
    verdict = escalated_verdict(tmp_path)
    assert verdict.verification is not None
    provenance = verdict.verification.provenance
    local = provenance.escalation.local_provenance  # type: ignore[union-attr]
    assert local is not None
    with pytest.raises(ValidationError):
        GenerationVerificationProvenance.model_validate(
            local.model_dump(mode="python") | {"escalation": provenance.escalation}
        )


def test_trust_needs_both_verifiers(tmp_path: Path) -> None:
    verdict = escalated_verdict(tmp_path)
    assert verdict.verification is not None
    provenance = verdict.verification.provenance
    assert provenance.is_trusted_verifier
    label = provenance.escalation
    assert label is not None and label.local_provenance is not None
    untrusted_local = label.local_provenance.model_copy(
        update={"independence_scope": "model", "relation": "same_model"}
    )
    weakened = provenance.model_copy(
        update={"escalation": label.model_copy(update={"local_provenance": untrusted_local})}
    )
    assert not weakened.is_trusted_verifier


def test_planner_identity_cannot_diverge_between_the_local_and_the_claude_evidence(
    tmp_path: Path,
) -> None:
    verdict = escalated_verdict(tmp_path)
    assert verdict.verification is not None
    provenance = verdict.verification.provenance
    label = provenance.escalation
    assert label is not None and label.local_provenance is not None
    forged = label.local_provenance.model_copy(update={"planner_provider_id": "external"})
    with pytest.raises(ValidationError):  # 1.4
        GenerationVerificationProvenance.model_validate(
            provenance.model_dump(mode="python")
            | {"escalation": label.model_copy(update={"local_provenance": forged})}
        )


def test_a_multibyte_prompt_binds_identically_across_local_claude_and_verdict(
    tmp_path: Path,
) -> None:
    text, ledger = tags_ledger("entity:con ngựa 🎨, attribute:lông đen, negative:cái thìa")
    candidate = generation_candidate(0, "red")
    escalation, _, _ = escalation_for(
        tmp_path, claude_reply(request_for(candidate, ledger=ledger, prompt=text))
    )
    result = accept(
        [candidate],
        ScriptedTransport(answers={"r0": UNCLEAR}),
        escalation,
        ledger=ledger,
        prompt=text,
    )
    verdict = result.ranked[0]
    assert verdict.verification is not None
    provenance = verdict.verification.provenance
    label = provenance.escalation
    assert label is not None and label.local_provenance is not None
    assert (
        provenance.original_prompt_sha256
        == label.local_provenance.original_prompt_sha256
        == verdict.original_prompt_sha256
        == ledger.original_prompt_sha256
    )
    assert verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS  # 8.1


# --- the label contract is an allowlist ---------------------------------------------------


def valid_label(tmp_path: Path) -> GenerationVerificationEscalation:
    verdict = escalated_verdict(tmp_path)
    assert verdict.verification is not None and verdict.verification.provenance.escalation
    return verdict.verification.provenance.escalation


def test_the_label_contract_rejects_each_inconsistent_form(tmp_path: Path) -> None:
    label = valid_label(tmp_path)
    fields = label.model_dump(mode="python") | {"local_provenance": label.local_provenance}
    GenerationVerificationEscalation.model_validate(fields)  # The valid form loads.
    ref = VerificationCheckRef(kind="requirement", check_id=LEDGER.requirements[0].id)
    bad_updates: list[dict[str, Any]] = [
        {"local_outcome": "error"},  # An error needs its code and no local provenance.
        {"local_error_code": "visual_verifier_output_invalid"},  # A code needs the error outcome.
        {"local_provenance": None},  # An unverifiable outcome needs its provenance.
        {"claude_evidence_request_id": label.local_evidence_request_id},
        {"claude_filled": (ref, ref)},  # Not unique.
        {"claude_filled": (VerificationCheckRef(kind="preservation", check_id="p1"),)},
        {"trigger": "always"},
        {"unexpected": 1},
    ]
    for update in bad_updates:
        with pytest.raises(ValidationError):
            GenerationVerificationEscalation.model_validate(fields | update)


@settings(max_examples=80, deadline=None, derandomize=True)
@given(
    outcome=st.sampled_from(["error", "unverifiable"]),
    with_code=st.booleans(),
    with_provenance=st.booleans(),
    same_ids=st.booleans(),
    filled=st.integers(0, 2),
    duplicate=st.booleans(),
    kind=st.sampled_from(["requirement", "preservation"]),
)
def test_the_label_validates_exactly_the_allowlisted_combinations(
    outcome: str,
    with_code: bool,
    with_provenance: bool,
    same_ids: bool,
    filled: int,
    duplicate: bool,
    kind: str,
) -> None:
    local = _shared_label_material()
    refs = [VerificationCheckRef(kind=kind, check_id=f"req-{n}") for n in range(filled)]
    if duplicate and refs:
        refs.append(refs[0])
    fields: dict[str, Any] = {
        "trigger": "per_request",
        "local_outcome": outcome,
        "local_error_code": "visual_verifier_output_invalid" if with_code else None,
        "local_evidence_request_id": local.request_id,
        "claude_evidence_request_id": local.request_id if same_ids else "claude-id",
        "local_provenance": local if with_provenance else None,
        "claude_filled": tuple(refs),
        "disagreements": (),
    }
    # The allowlist, written independently of the validator.
    merged = outcome == "unverifiable"
    allowed = (
        with_code is (outcome == "error")
        and with_provenance is merged
        and not same_ids
        and (merged or not refs)
        and len(refs) == len(set(refs))
        and all(item.kind == "requirement" for item in refs)
    )
    try:
        GenerationVerificationEscalation.model_validate(fields)
        loaded = True
    except ValidationError:
        loaded = False
    assert loaded is allowed


_MATERIAL: list[GenerationVerificationProvenance] = []


def _shared_label_material() -> GenerationVerificationProvenance:
    if not _MATERIAL:
        candidate = generation_candidate(0, "red")
        transport = ScriptedTransport(answers={"r0": UNCLEAR})
        report = asyncio.run(
            real_verifier(transport).verify_generation_live(request_for(candidate))
        )
        _MATERIAL.append(report.provenance)
    return _MATERIAL[0]


# --- display, composition and configuration -----------------------------------------------


def test_the_ranking_summary_labels_the_escalation(tmp_path: Path) -> None:
    verdict = escalated_verdict(tmp_path)
    summary = verdict_summary(verdict, 1)
    assert summary["escalation"]["provider_id"] == "claude"
    assert summary["escalation"]["model_id"] == CLAUDE_MODEL
    assert summary["escalation"]["trigger"] == "per_request"
    assert summary["escalation"]["local_outcome"] == "unverifiable"
    local_only = accept([generation_candidate(0, "red")], ScriptedTransport(), None).ranked[0]
    assert "escalation" not in verdict_summary(local_only, 1)


def test_the_factory_composes_only_with_the_profile_role_and_reads_no_key(tmp_path: Path) -> None:
    paths(tmp_path)
    raw = overlaid("dev")
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    composed = generation_escalation_from_settings(resolved, VisualEvidenceStore())
    assert isinstance(composed, ClaudeGenerationEscalation)
    raw["claude"]["escalation"]["roles"]["verification"]["enabled"] = False
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    assert generation_escalation_from_settings(resolved, VisualEvidenceStore()) is None
    assert escalation_controller_from_settings(resolved, "verification") is None
    assert DummySecretLoader().calls == 0 and FakeFactory(FakeClient()).calls == []


def test_the_escalator_refuses_a_foreign_verifier_identity(tmp_path: Path) -> None:
    controller, _, _ = controller_for(
        tmp_path, configured=escalation_settings(roles=("verification",))
    )
    wrong = claude_settings().model_copy(update={"verifier_model_id": "claude-other"})
    with pytest.raises(ValueError, match="identity mismatch"):
        ClaudeGenerationEscalation(
            controller,
            project_root=tmp_path,
            settings=wrong,
            evidence_store=VisualEvidenceStore(),
            disagreement_directory=REVIEW_DIR,
        )
    planner_only, _, _ = controller_for(
        tmp_path / "planner", configured=escalation_settings(roles=("planner",))
    )
    with pytest.raises(ValueError, match="not enabled"):
        ClaudeGenerationEscalation(
            planner_only,
            project_root=tmp_path,
            settings=claude_settings(),
            evidence_store=VisualEvidenceStore(),
            disagreement_directory=REVIEW_DIR,
        )


@pytest.mark.parametrize(
    ("code", "label"),
    [
        (PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED, "failed_usd_budget_exhausted"),
        (PlannerEscalationFailureCode.BUDGET_EXHAUSTED, "failed_budget_exhausted"),
    ],
)
def test_a_claude_budget_refusal_keeps_its_closed_code_and_the_candidate_stays_unverified(
    tmp_path: Path, code: PlannerEscalationFailureCode, label: str
) -> None:
    candidate = generation_candidate(0, "red")
    escalation, _store, _claude = escalation_for(tmp_path)

    async def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise PlannerProviderError(PlannerAttemptOutcome.RATE_LIMITED, escalation_failure_code=code)

    escalation.verify = refused  # type: ignore[method-assign]
    local = _LocalResult(candidate)
    local.request = request_for(candidate)
    asyncio.run(
        _verify_locally(
            local,
            verifier=real_verifier(ScriptedTransport(answers={"r0": UNCLEAR})),
            deadline_monotonic=None,
        )
    )
    verdict = _judge(local, job_id=JOB_ID, ledger=LEDGER, refs=(), cap_reasons=())
    escalated = asyncio.run(
        _escalate(
            escalation,
            {0: local},
            [verdict],
            job_id=JOB_ID,
            refs=(),
            mode="off",
            deadline_monotonic=None,
        )
    )
    assert escalated is None and local.escalation_failure == label
    blocked = _judge(local, job_id=JOB_ID, ledger=LEDGER, refs=(), cap_reasons=())
    assert blocked.status is UNVERIFIED
    assert f"claude_escalation_{label}" in blocked.reason_codes
